"""Run in a QGIS Python environment with python -m unittest discover -s tests."""

import tempfile
import unittest
from unittest.mock import Mock, patch

from qgis.PyQt.QtCore import QObject, QSettings, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QDockWidget, QMainWindow, QWidget

from zoom_level.zoom_level import ZoomLevel


class Canvas(QObject):
    scaleChanged = pyqtSignal(float)


class DockLayoutTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = QSettings(directory.name + '/test.ini', QSettings.Format.IniFormat)
        factory = patch('zoom_level.zoom_level.QSettings', return_value=settings)
        factory.start()
        self.addCleanup(factory.stop)
        self.start()
        self.window.tabifyDockWidget(self.other, self.plugin.dockwidget)
        self.plugin.dockwidget.raise_()
        self.app.processEvents()

    def start(self, state=None, scale=50000):
        self.window = QMainWindow()
        self.addCleanup(self.window.close)
        self.window.resize(800, 600)
        self.window.setCentralWidget(QWidget())
        self.other = QDockWidget('Other panel', self.window)
        self.other.setObjectName('other-panel')
        self.other.setWidget(QWidget())
        self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.other)

        iface = Mock()
        iface.mainWindow.return_value = self.window
        self.canvas = Canvas()
        self.canvas.scale = Mock(return_value=scale)
        self.canvas.zoomScale = Mock()
        iface.mapCanvas.return_value = self.canvas
        iface.addDockWidget.side_effect = self.window.addDockWidget
        iface.removeDockWidget.side_effect = self.window.removeDockWidget
        self.plugin = ZoomLevel(iface)
        self.plugin.initGui()
        self.window.show()
        if state is not None:
            self.assertTrue(self.window.restoreState(state))
        self.app.processEvents()

    def restart(self, scale=50000):
        # QGIS saves its layout before unloading plugins, then restores it
        # after the next session's plugins have registered their docks.
        state = self.window.saveState()
        self.plugin.unload()
        self.window.close()
        self.start(state, scale)

    def assertZoomTabSelected(self):
        self.app.processEvents()
        dock = self.plugin.dockwidget
        self.assertIn(dock, self.window.tabifiedDockWidgets(self.other))
        self.assertFalse(dock.visibleRegion().isEmpty())

    def test_reopened_from_panels_menu_before_restart(self):
        self.plugin.dockwidget.close()
        self.plugin.dockwidget.toggleViewAction().trigger()
        self.assertZoomTabSelected()
        self.restart()
        self.assertZoomTabSelected()

    def test_closed_at_restart_then_reopened_from_toolbar(self):
        self.plugin.dockwidget.close()
        self.restart()
        self.assertTrue(self.plugin.dockwidget is None or self.plugin.dockwidget.isHidden())
        self.plugin.actions[0].trigger()
        self.assertZoomTabSelected()

    def test_toolbar_reuses_tab_and_signal_connections(self):
        for _ in range(2):
            self.plugin.dockwidget.close()
            self.plugin.actions[0].trigger()
            self.assertZoomTabSelected()
        self.plugin.dockwidget.zoomValue.stepUp()
        self.canvas.zoomScale.assert_called_once()

    def test_background_tab_stays_in_group_without_stealing_focus(self):
        self.other.raise_()
        self.app.processEvents()
        self.restart()
        self.assertIn(self.plugin.dockwidget, self.window.tabifiedDockWidgets(self.other))
        self.assertFalse(self.other.visibleRegion().isEmpty())
        self.plugin.actions[0].trigger()
        self.assertZoomTabSelected()

    def test_scale_change_while_closed_does_not_zoom_the_map(self):
        self.plugin.dockwidget.close()
        self.canvas.scale.return_value = 100000
        self.canvas.scaleChanged.emit(100000)
        self.canvas.zoomScale.assert_not_called()

    def test_hidden_dock_waits_for_a_valid_canvas_scale(self):
        self.plugin.dockwidget.close()
        self.restart(scale=0)
        dock = self.plugin.dockwidget
        self.assertTrue(dock.isHidden())
        self.assertEqual(dock.xyzValue.text(), '')
        self.canvas.scale.return_value = 591658688 / 1024
        self.canvas.scaleChanged.emit(self.canvas.scale())
        self.assertEqual(dock.zoomValue.value(), 10)
        self.assertEqual(dock.xyzValue.text(), '10')
        self.assertEqual(dock.vectorValue.text(), '9')
        self.canvas.zoomScale.assert_not_called()

    def test_invalid_scale_preserves_the_last_zoom(self):
        previous = self.plugin.dockwidget.zoomValue.value()
        for scale in (-1, float('nan'), float('inf'), float('-inf')):
            with self.subTest(scale=scale):
                self.canvas.scale.return_value = scale
                self.plugin.displayZoomLevel()
                self.assertEqual(self.plugin.dockwidget.zoomValue.value(), previous)
