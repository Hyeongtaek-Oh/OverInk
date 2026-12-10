import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import unittest
from unittest.mock import Mock, patch

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

import overink


class ConfigTests(unittest.TestCase):
    def test_invalid_shapes_fall_back_to_defaults(self):
        for value in ([], None, 123, "settings", {"custom": None},
                      {"custom": 123}, {"custom": "red"},
                      {"custom": [123, None, {}, [], "invalid"]}):
            with self.subTest(value=value), patch.object(
                    overink.Path, "read_text", return_value=json.dumps(value)):
                cfg = overink.load_config()
                self.assertEqual(cfg["custom"], [])
                self.assertEqual(cfg["keys"], overink.DEFAULT_KEYS)

    def test_valid_settings_survive_invalid_entries(self):
        value = {"custom": [None, "#123456", "#123456", "#ff3b30"],
                 "keys": {"undo": "Alt+Z", "redo": 123}}
        with patch.object(overink.Path, "read_text", return_value=json.dumps(value)):
            cfg = overink.load_config()
        self.assertEqual(cfg["custom"], ["#123456"])
        self.assertEqual(cfg["keys"]["undo"], "Alt+Z")
        self.assertEqual(cfg["keys"]["redo"], overink.DEFAULT_KEYS["redo"])


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch.object(overink.Path, "read_text", return_value="{}"):
            self.ov = overink.Overlay()
        self.stroke = overink.Stroke(overink.PEN, QColor("red"), 4,
                                      [QPointF(50, 50), QPointF(100, 50)])
        self.ov.strokes = [self.stroke]
        self.ov.undo_stack = [("add", self.stroke)]
        self.ov._erase_at(QPointF(50, 50))

    def tearDown(self):
        self.ov.close()

    def test_undo_mid_erase_then_redo_and_release(self):
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [self.stroke])
        self.assertEqual(self.ov.erased_now, [])
        self.ov.mouseReleaseEvent(None)
        self.assertEqual(len(self.ov.undo_stack), 1)
        self.ov.redo()
        self.assertEqual(self.ov.strokes, [])
        self.ov.undo()
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [])

    def test_mode_change_commits_pending_erase(self):
        self.ov.set_drawing_mode(False)
        self.assertEqual(self.ov.erased_now, [])
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [self.stroke])

    def test_clear_during_erase_keeps_history_valid(self):
        self.ov.clear()
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [self.stroke])

    def test_background_toggle_preserves_drawing_and_history(self):
        self.ov.undo()  # 진행 중인 삭제를 취소해 그림을 복구
        self.ov.summon()
        undo_before = list(self.ov.undo_stack)
        redo_before = list(self.ov.redo_stack)
        self.ov.hotkey_toggle()
        self.assertFalse(self.ov.isVisible())
        self.assertEqual(self.ov.strokes, [self.stroke])
        self.ov.hotkey_toggle()
        self.assertTrue(self.ov.isVisible())
        self.assertTrue(self.ov.drawing_mode)
        self.assertEqual(self.ov.strokes, [self.stroke])
        self.assertEqual(self.ov.undo_stack, undo_before)
        self.assertEqual(self.ov.redo_stack, redo_before)
        self.ov.redo()
        self.assertEqual(self.ov.strokes, [])
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [self.stroke])

    def test_overlapping_erase_buttons_preserve_history(self):
        left, right = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
        for first, second in ((left, right), (right, left)):
            with self.subTest(first=first):
                a = self.stroke
                b = overink.Stroke(overink.PEN, QColor("red"), 4,
                                   [QPointF(200, 50), QPointF(250, 50)])
                self.ov.strokes = [a, b]
                self.ov.undo_stack = [("add", a), ("add", b)]
                self.ov.redo_stack = []
                self.ov.erased_now = []
                self.ov.tool = overink.ERASER
                for button, pos, buttons in (
                        (first, QPointF(50, 50), first),
                        (second, QPointF(200, 50), left | right)):
                    event = Mock()
                    event.button.return_value = button
                    event.buttons.return_value = buttons
                    event.position.return_value = pos
                    self.ov.mousePressEvent(event)
                self.ov.mouseReleaseEvent(None)
                self.ov.mouseReleaseEvent(None)
                self.assertEqual(self.ov.strokes, [])
                self.ov.undo()
                self.assertEqual(self.ov.strokes, [b])
                self.ov.undo()
                self.assertEqual(self.ov.strokes, [a, b])
                self.ov.redo()
                self.ov.redo()
                self.assertEqual(self.ov.strokes, [])
                for _ in range(4):
                    self.ov.undo()
                self.assertEqual(self.ov.strokes, [])


class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch.object(overink.Path, "read_text", return_value="{}"), \
                patch.object(overink, "save_config"):
            self.ov = overink.Overlay()
        self.ov.resize(800, 600)
        self.ov.show()
        self.ov._render_cache()
        self.a = self.add(overink.Stroke(overink.PEN, QColor("red"), 4,
                                         [QPointF(100, 100), QPointF(150, 100)]))
        self.b = self.add(overink.Stroke(overink.RECT, QColor("blue"), 4,
                                         [QPointF(400, 400), QPointF(500, 450)]))
        self.t = self.add(overink.Stroke(overink.TEXT, QColor("green"), 4,
                                         [QPointF(100, 300)], text="한글 😀"))
        self.ov.set_tool(overink.SELECT)

    def tearDown(self):
        self.ov.close()

    def add(self, s):
        self.ov.current = s
        self.ov._finish_stroke()
        return s

    def mouse(self, kind, pos, button=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
        e = Mock()
        e.position.return_value = pos
        e.button.return_value = button
        e.buttons.return_value = button if kind != "release" else Qt.MouseButton.NoButton
        e.modifiers.return_value = mods
        {"press": self.ov.mousePressEvent, "move": self.ov.mouseMoveEvent,
         "release": self.ov.mouseReleaseEvent}[kind](e)

    def lasso(self, *pts):
        self.mouse("press", pts[0])
        for p in pts[1:]:
            self.mouse("move", p)
        self.mouse("release", pts[-1])

    def drag(self, start, end, mods=Qt.KeyboardModifier.NoModifier):
        self.mouse("press", start, mods=mods)
        self.mouse("move", (start + end) / 2, mods=mods)
        self.mouse("move", end, mods=mods)
        self.mouse("release", end, mods=mods)

    def assert_cache_consistent(self):
        img = self.ov._cache.toImage()
        self.ov._dirty()
        self.ov._render_cache()
        self.assertEqual(img, self.ov._cache.toImage())

    def test_lasso_selects_strokes_mostly_inside(self):
        # 펜 획과 글자를 둘러쌈, 사각형은 밖
        self.lasso(QPointF(50, 50), QPointF(350, 50), QPointF(350, 380), QPointF(50, 380))
        self.assertEqual(set(self.ov.selection), {self.a, self.t})
        # 사각형에 살짝만 걸침 → 선택 안 됨
        self.lasso(QPointF(380, 380), QPointF(420, 380), QPointF(420, 470), QPointF(380, 470))
        self.assertEqual(self.ov.selection, [])

    def test_click_selects_topmost_and_escape_deselects(self):
        self.lasso(QPointF(125, 100))
        self.assertEqual(self.ov.selection, [self.a])
        e = Mock()
        e.key.return_value = Qt.Key.Key_Escape
        e.modifiers.return_value = Qt.KeyboardModifier.NoModifier
        self.ov.keyPressEvent(e)
        self.assertEqual(self.ov.selection, [])
        self.assertTrue(self.ov.drawing_mode)  # Esc가 투과 모드로 넘어가지 않음

    def test_move_and_undo_redo(self):
        self.lasso(QPointF(50, 50), QPointF(350, 50), QPointF(350, 380), QPointF(50, 380))
        self.drag(QPointF(120, 100), QPointF(170, 140))
        self.assertEqual(self.a.points[0], QPointF(150, 140))
        self.assertEqual(self.t.points[0], QPointF(150, 340))
        self.assertEqual(self.b.points[0], QPointF(400, 400))
        self.assert_cache_consistent()
        self.ov.undo()
        self.assertEqual(self.a.points[0], QPointF(100, 100))
        self.assertEqual(self.t.points[0], QPointF(100, 300))
        self.assert_cache_consistent()
        self.ov.redo()
        self.assertEqual(self.a.points[0], QPointF(150, 140))
        self.assert_cache_consistent()

    def test_delete_selection_and_undo_keeps_order(self):
        self.lasso(QPointF(50, 50), QPointF(350, 50), QPointF(350, 380), QPointF(50, 380))
        self.ov.delete_selection()
        self.assertEqual(self.ov.strokes, [self.b])
        self.assert_cache_consistent()
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [self.a, self.b, self.t])
        self.assert_cache_consistent()

    def test_duplicate_shortcut_and_ctrl_drag(self):
        self.lasso(QPointF(125, 100))
        self.ov.duplicate_selection()
        self.assertEqual(len(self.ov.strokes), 4)
        copy = self.ov.strokes[-1]
        self.assertIsNot(copy, self.a)
        self.assertEqual(copy.points[0], QPointF(124, 124))
        self.assertEqual(self.ov.selection, [copy])
        self.drag(QPointF(150, 124), QPointF(150, 224), Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(self.ov.strokes), 5)
        self.assertEqual(copy.points[0], QPointF(124, 124))  # 원본은 그대로
        self.assertEqual(self.ov.strokes[-1].points[0], QPointF(124, 224))
        self.assert_cache_consistent()
        self.ov.undo()
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [self.a, self.b, self.t])
        self.assert_cache_consistent()

    def test_ctrl_click_without_moving_adds_nothing(self):
        self.lasso(QPointF(125, 100))
        self.drag(QPointF(125, 100), QPointF(125, 100), Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.ov.strokes, [self.a, self.b, self.t])
        self.assertEqual(self.ov.selection, [self.a])
        self.assert_cache_consistent()

    def test_recolor_selection_merges_palette_drags(self):
        self.lasso(QPointF(50, 50), QPointF(350, 50), QPointF(350, 380), QPointF(50, 380))
        depth = len(self.ov.undo_stack)
        for c in ("#111111", "#222222", "#333333"):  # 팔레트에서 끌며 고르는 상황
            self.ov.set_color(c)
        self.assertEqual(len(self.ov.undo_stack), depth + 1)
        self.assertEqual(self.a.color.name(), "#333333")
        self.assertEqual(self.t.color.name(), "#333333")
        self.assertEqual(self.b.color.name(), "#0000ff")
        self.assertEqual(self.ov.tool, overink.SELECT)
        self.assert_cache_consistent()
        self.ov.undo()
        self.assertEqual(self.a.color.name(), "#ff0000")
        self.assertEqual(self.t.color.name(), "#008000")
        self.assert_cache_consistent()

    def test_erasing_selected_stroke_drops_it_from_selection(self):
        self.lasso(QPointF(50, 50), QPointF(350, 50), QPointF(350, 380), QPointF(50, 380))
        self.mouse("press", QPointF(125, 100), Qt.MouseButton.RightButton)
        self.mouse("release", QPointF(125, 100), Qt.MouseButton.RightButton)
        self.assertEqual(self.ov.selection, [self.t])
        self.ov.delete_selection()
        self.ov.undo()
        self.ov.undo()
        self.assertEqual(self.ov.strokes, [self.a, self.b, self.t])

    def handle_drag(self, name, delta, mods=Qt.KeyboardModifier.NoModifier):
        start = self.ov._handle_points()[name]
        self.mouse("press", start, mods=mods)
        self.mouse("move", start + delta / 2, mods=mods)
        self.mouse("move", start + delta, mods=mods)
        self.mouse("release", start + delta, mods=mods)

    def test_corner_handle_scales_uniformly_with_width_and_text(self):
        self.lasso(QPointF(50, 50), QPointF(350, 50), QPointF(350, 380), QPointF(50, 380))
        geo = QRectF()
        for st in self.ov.selection:
            geo = geo.united(st.path().boundingRect())
        origin = geo.topLeft()  # 반대쪽 실제 가장자리가 고정점
        before_a = [QPointF(p) for p in self.a.points]
        self.handle_drag("br", QPointF(geo.width(), geo.height()))  # 대각선으로 두 배
        for p0, p1 in zip(before_a, self.a.points):
            self.assertAlmostEqual(p1.x() - origin.x(), 2 * (p0.x() - origin.x()), places=3)
            self.assertAlmostEqual(p1.y() - origin.y(), 2 * (p0.y() - origin.y()), places=3)
        self.assertAlmostEqual(self.a.width, 8)
        self.assertAlmostEqual(self.t.scale, 2)
        self.assertEqual(self.t.width, 4)  # 글자는 굵기 대신 비율로
        self.assertEqual(self.b.points[0], QPointF(400, 400))
        self.assert_cache_consistent()
        self.ov.undo()
        self.assertEqual(self.a.points, before_a)
        self.assertAlmostEqual(self.a.width, 4)
        self.assertAlmostEqual(self.t.scale, 1)
        self.assert_cache_consistent()
        self.ov.redo()
        self.assertAlmostEqual(self.t.scale, 2)
        self.assert_cache_consistent()

    def test_edge_handle_stretches_one_axis_only(self):
        self.lasso(QPointF(380, 380), QPointF(520, 380), QPointF(520, 470), QPointF(380, 470))
        self.assertEqual(self.ov.selection, [self.b])
        y0 = [p.y() for p in self.b.points]
        self.handle_drag("r", QPointF(100, 30))
        self.assertEqual([p.y() for p in self.b.points], y0)
        self.assertGreater(self.b.points[1].x(), 500)
        self.assertEqual(self.b.points[0].x(), 400)  # 왼쪽 변 고정
        self.assertEqual(self.b.width, 4)
        self.assert_cache_consistent()

    def test_handle_cannot_flip_or_collapse(self):
        self.lasso(QPointF(380, 380), QPointF(520, 380), QPointF(520, 470), QPointF(380, 470))
        self.handle_drag("br", QPointF(-1000, -1000))
        r = QRectF(self.b.points[0], self.b.points[1])
        self.assertGreater(r.width(), 0)
        self.assertGreater(r.height(), 0)

    def test_scaled_copy_keeps_scale(self):
        self.lasso(QPointF(125, 300) + QPointF(5, 5))
        self.assertEqual(self.ov.selection, [self.t])
        self.handle_drag("br", QPointF(40, 20))
        sc = self.t.scale
        self.ov.duplicate_selection()
        self.assertEqual(self.ov.strokes[-1].scale, sc)
        self.assert_cache_consistent()

    def test_wheel_ignored_with_lasso_tool(self):
        e = Mock()
        e.angleDelta.return_value = QPoint(0, 120)
        self.ov.wheelEvent(e)
        self.assertEqual(self.ov.pen_width, 4)
        self.assertFalse(self.ov.show_size_label)
        self.ov.set_tool(overink.PEN)
        self.ov.wheelEvent(e)
        self.assertEqual(self.ov.pen_width, 5)

    def test_switching_tool_clears_selection(self):
        self.lasso(QPointF(125, 100))
        self.ov.set_tool(overink.PEN)
        self.assertEqual(self.ov.selection, [])


if __name__ == "__main__":
    unittest.main()
