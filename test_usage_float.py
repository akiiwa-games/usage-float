import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import usage_float as usage_float_module


from usage_float import (
    BG_OPACITY_DEFAULT,
    DEFAULT_PROVIDERS,
    MonitorInfo,
    TEXT_OPACITY_DEFAULT,
    WALLPAPER_DIR_WEIGHT_MAX,
    WALLPAPER_DIR_WEIGHT_MIN,
    WALLPAPER_DIR_WEIGHT_SPINBOX_WIDTH,
    WALLPAPER_RANDOM_MODE_DIRECTORY,
    WALLPAPER_RANDOM_MODE_GLOBAL,
    _DoubleCtrlDetector,
    _PendingFileDrops,
    _apply_layer_opacities,
    _build_mpv_wallpaper_command,
    _build_wallpaper_playback_order,
    _with_preferred_wallpaper_first,
    _choose_panel_monitor,
    _clamp_opacity,
    _collect_wallpaper_media,
    _collect_wallpaper_media_folders,
    _compact_row_height,
    _commit_wallpaper_settings_before_close,
    _dropped_wallpaper_videos,
    _enabled_wallpaper_folders,
    _effective_card_height,
    _format_refresh_control,
    _install_windows_file_drop,
    _monitor_label,
    _merge_wallpaper_weight_values,
    _normalize_wallpaper_weights,
    _normalize_wallpaper_folders,
    _normalize_wallpaper_disabled_folders,
    _other_shortcut_key_down,
    _panel_grid_shape,
    _panel_layout_key,
    _panel_metrics,
    _point_in_box,
    _randomize_wallpaper_session,
    _report_tk_callback_exception,
    _tk_geometry,
    _wallpaper_path_key,
    claude_reset_status,
    consume_codex_reset_card,
    fetch_codex_reset_cards,
    format_remaining,
    iter_display_rows,
    parse_claude_reset_status,
    row_opens_reset_ui,
    ProviderUsage,
    UsageWindow,
)


def setUpModule():
    temporary = TemporaryDirectory()
    unittest.addModuleCleanup(temporary.cleanup)
    for patcher in (
        patch.object(usage_float_module, 'CACHE_PATH', Path(temporary.name) / 'cache.json'),
        patch.object(usage_float_module.urllib.request, 'urlopen', side_effect=AssertionError('Unmocked network in unit test')),
    ):
        patcher.start()
        unittest.addModuleCleanup(patcher.stop)


class LanguageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.config_path = Path(self.temporary.name) / "config.json"
        for patcher in (
            patch.object(usage_float_module, "CONFIG_PATH", self.config_path),
            patch.object(usage_float_module, "_ACTIVE_LANGUAGE", "zh"),
            patch.object(usage_float_module, "_docs_shot_active", return_value=False),
            patch.dict(os.environ, {"USAGE_FLOAT_DOCS_SHOT_ROOT": ""}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_default_language_is_chinese_even_after_english_was_active(self) -> None:
        usage_float_module._ACTIVE_LANGUAGE = "en"
        self.assertEqual(usage_float_module.load_config()["language"], "zh")
        self.config_path.write_text('{"font_size": 12}', encoding="utf-8")
        self.assertEqual(usage_float_module.load_config()["language"], "zh")
        self.assertEqual(usage_float_module._tr("设置", "Settings"), "设置")

    def test_language_normalization(self) -> None:
        for value, expected in (("EN", "en"), ("en-US", "en"), ("ZH-CN", "zh"),
                                ("zh", "zh"), ("en", "en"), ("fr", "zh"),
                                (None, "zh"), (42, "zh"), (" en ", "en")):
            with self.subTest(value=value):
                self.config_path.write_text(json.dumps({"language": value}), encoding="utf-8")
                self.assertEqual(usage_float_module.load_config()["language"], expected)
                self.assertEqual(usage_float_module._ACTIVE_LANGUAGE, expected)

    def test_english_round_trip_and_language_switch_preserve_other_settings(self) -> None:
        self.config_path.write_text('{"language": "en", "font_size": 12}', encoding="utf-8")
        cfg = usage_float_module.load_config()
        usage_float_module.save_config(cfg)
        self.assertEqual(json.loads(self.config_path.read_text())["language"], "en")
        self.assertEqual(usage_float_module.load_config()["language"], "en")
        state = {"font_size": 12}
        usage_float_module._set_language(cfg, state, "ZH-CN")
        self.assertEqual(state["language"], "zh")
        self.assertEqual(cfg["font_size"], 12)
        self.assertEqual(state["font_size"], 12)
        self.assertEqual(json.loads(self.config_path.read_text())["language"], "zh")
        usage_float_module._set_language(cfg, state, "EN-US")
        self.assertEqual(usage_float_module._tr("设置", "Settings"), "Settings")
        self.assertEqual(state["language"], "en")

    def test_translation_override_and_stable_labels(self) -> None:
        self.assertEqual(usage_float_module._tr("设置", "Settings", "en"), "Settings")
        self.assertEqual(usage_float_module._tr("设置", "Settings", "zh"), "设置")
        for language, expected in (("en", "Update failed"), ("zh", "更新失败")):
            usage_float_module._ACTIVE_LANGUAGE = language
            self.assertEqual(usage_float_module._ui("更新失败"), expected)
            self.assertEqual(usage_float_module._ui("Update failed"), expected)
        self.assertEqual(usage_float_module._ui("custom account name"), "custom account name")

    def test_relative_time_and_refresh_controls_in_both_languages(self) -> None:
        for language, expected in (
            ("zh", ("尚未更新", "刚刚", "30 秒前", "2 分钟前", "2 小时前", "2 天前")),
            ("en", ("Not updated yet", "just now", "30s ago", "2m ago", "2h ago", "2d ago")),
        ):
            usage_float_module._ACTIVE_LANGUAGE = language
            with self.subTest(language=language):
                actual = tuple(usage_float_module.format_relative(ts, now=200000)
                               for ts in (None, 199995, 199970, 199880, 192800, 27200))
                self.assertEqual(actual, expected)
        self.assertEqual(_format_refresh_control(199880, False, 200000),
                         "Updated 2m ago · Click to refresh")
        self.assertEqual(_format_refresh_control(199880, True, 200000), "Refreshing…")
        self.assertEqual(_format_refresh_control(199880, False, 200000, compact=True),
                         "Updated 2m ago  ↻")
        usage_float_module._ACTIVE_LANGUAGE = "zh"
        self.assertEqual(_format_refresh_control(199880, False, 200000), "2 分钟前  ↻")
        self.assertEqual(_format_refresh_control(199880, True, 200000), "更新中…  ↻")

    def test_reset_status_and_results_follow_runtime_language(self) -> None:
        for language, status, failure in (("en", "Available", "No reset credit selected"),
                                          ("zh", "可用", "没有选中任何重置卡")):
            usage_float_module._ACTIVE_LANGUAGE = language
            self.assertEqual(usage_float_module._ui(
                usage_float_module.CODEX_RESET_CARD_STATUS_TEXT["available"]), status)
            self.assertEqual(consume_codex_reset_card("", request_id="unused"),
                             (False, failure))
        usage_float_module._ACTIVE_LANGUAGE = "en"
        with patch.object(usage_float_module, "claude_organization_uuid", return_value="org"), patch.object(
            usage_float_module, "claude_authorized_json",
            return_value=(200, {"result": "not_limited"}),
        ):
            result = usage_float_module.claim_claude_reset("grant", request_id="request")
        self.assertFalse(result.ok)
        self.assertIn("Usage limit not reached", result.message)
        with patch.object(usage_float_module, "claude_organization_uuid", return_value="org"), patch.object(
            usage_float_module, "claude_authorized_json",
            return_value=(200, {"result": "already_used"}),
        ):
            result = usage_float_module.claim_claude_session_reset()
        self.assertEqual(result.message, "This week’s 5-hour reset has already been used.")
        self.assertEqual(usage_float_module._ui(usage_float_module.CLAUDE_SESSION_REASON_TEXT["tier"]),
                         "Your subscription does not include 5-hour resets")


class WallpaperBackendTests(unittest.TestCase):
    class FixedRandom:
        def __init__(self, first_name: str, percent: float = 42.5) -> None:
            self.first_name = first_name
            self.percent = percent

        def shuffle(self, values: list[Path]) -> None:
            values.sort(key=lambda path: path.name != self.first_name)

        def uniform(self, _start: float, _end: float) -> float:
            return self.percent

    def test_media_collection_is_recursive_stable_and_filtered(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "nested").mkdir()
            (root / "b.MP4").write_bytes(b"")
            (root / "nested" / "a.png").write_bytes(b"")
            (root / "ignore.txt").write_text("no", encoding="utf-8")

            files = _collect_wallpaper_media(root)

        self.assertEqual([path.name for path in files], ["b.MP4", "a.png"])

    def test_folder_list_migrates_legacy_value_and_deduplicates(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)

            migrated = _normalize_wallpaper_folders([], root)
            deduplicated = _normalize_wallpaper_folders([root, str(root)])

        self.assertEqual(migrated, [str(root.resolve())])
        self.assertEqual(deduplicated, [str(root.resolve())])

    def test_load_config_migrates_the_saved_single_folder(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            legacy_folder = Path(temp_dir) / "media"
            config_path.write_text(
                json.dumps({"wallpaper_folder": str(legacy_folder)}),
                encoding="utf-8",
            )
            with patch.object(usage_float_module, "CONFIG_PATH", config_path):
                config = usage_float_module.load_config()

        self.assertEqual(config["wallpaper_folders"], [str(legacy_folder.resolve())])
        self.assertEqual(config["wallpaper_folder"], str(legacy_folder.resolve()))
        self.assertEqual(config["wallpaper_disabled_folders"], [])

    def test_disabled_folders_are_limited_to_saved_roots_and_keep_root_order(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "first"
            second = root / "second"
            missing = root / "removed"
            folders = [str(first), str(second)]

            disabled = _normalize_wallpaper_disabled_folders(
                [str(second), str(missing), str(second)],
                folders,
            )

        self.assertEqual(disabled, [str(second.resolve())])

    def test_enabled_folders_exclude_disabled_roots_without_deleting_them(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "first"
            second = root / "second"
            folders = [str(first), str(second)]

            enabled = _enabled_wallpaper_folders(folders, [str(first)])

        self.assertEqual(enabled, [str(second.resolve())])
        self.assertEqual(
            _normalize_wallpaper_folders(folders),
            [str(first.resolve()), str(second.resolve())],
        )

    def test_multiple_roots_merge_media_without_overlap_duplicates(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            nested = root / "nested"
            nested.mkdir()
            (root / "root.jpg").write_bytes(b"")
            (nested / "nested.mp4").write_bytes(b"")

            files = _collect_wallpaper_media_folders([str(root), str(nested)])

        self.assertEqual([path.name for path in files], ["nested.mp4", "root.jpg"])

    def test_preferred_drop_stays_first_without_reshuffling_the_queue(self) -> None:
        current = [Path("queue") / "a.mp4", Path("queue") / "b.mp4"]
        dropped = Path("other") / "dragged.mp4"

        kept, start = _build_wallpaper_playback_order(
            current,
            preferred_first=dropped,
            keep_order=True,
            rng=self.FixedRandom("b.mp4"),
        )
        reshuffled, _reshuffled_start = _build_wallpaper_playback_order(
            [*current, dropped],
            preferred_first=dropped,
            keep_order=False,
            rng=self.FixedRandom("b.mp4"),
        )

        self.assertIsNone(start)
        self.assertEqual(kept, [dropped, *current])
        self.assertEqual(kept, _with_preferred_wallpaper_first(current, dropped))
        self.assertEqual(reshuffled[0], dropped)
        self.assertEqual(reshuffled[1].name, "b.mp4")

    def test_dropped_video_filter_accepts_supported_files_only(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            video = root / "opening.MP4"
            image = root / "still.jpg"
            video.write_bytes(b"")
            image.write_bytes(b"")

            videos = _dropped_wallpaper_videos(
                [str(video), str(image), str(video), str(root / "missing.mkv")]
            )

        self.assertEqual(videos, [video.resolve()])

    def test_pending_file_drops_are_drained_without_raising_into_tk(self) -> None:
        delivered: list[list[str]] = []
        errors: list[str] = []
        queue = _PendingFileDrops(delivered.append)
        queue.push(["opening.mp4", "extra.mkv"])
        queue.push([])
        queue.drain()
        self.assertEqual(delivered, [["opening.mp4", "extra.mkv"]])

        def boom(_files: list[str]) -> None:
            raise RuntimeError("boom")

        failing = _PendingFileDrops(boom)
        with patch.object(usage_float_module, "_log_exception", lambda _prefix="error": errors.append(_prefix)):
            failing.push(["bad.mp4"])
            failing.drain()

        self.assertEqual(errors, ["file drop"])
        self.assertEqual(delivered, [["opening.mp4", "extra.mkv"]])

    def test_ole_drop_target_registers_on_a_real_tk_window(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        cleanup = None
        try:
            root.update_idletasks()
            cleanup = _install_windows_file_drop(root, lambda _files: None)
            self.assertTrue(getattr(cleanup, "_registered", False))
        finally:
            if cleanup is not None:
                cleanup()
            root.destroy()

    def test_first_drop_target_still_delivers_after_a_second_install(self) -> None:
        """The panel installs on the root and the background layer; a drop on the root must still deliver."""
        if sys.platform != "win32":
            self.skipTest("Windows only")
        import ctypes
        from ctypes import wintypes
        import tkinter as tk

        shell32 = ctypes.WinDLL("shell32")
        shell32.SHParseDisplayName.argtypes = [
            wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
            wintypes.ULONG, ctypes.POINTER(wintypes.ULONG),
        ]
        shell32.SHParseDisplayName.restype = ctypes.c_long
        shell32.ILClone.argtypes = [ctypes.c_void_p]
        shell32.ILClone.restype = ctypes.c_void_p
        shell32.ILRemoveLastID.argtypes = [ctypes.c_void_p]
        shell32.ILFindLastID.argtypes = [ctypes.c_void_p]
        shell32.ILFindLastID.restype = ctypes.c_void_p
        shell32.ILFree.argtypes = [ctypes.c_void_p]
        shell32.SHCreateDataObject.argtypes = [
            ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
        ]
        shell32.SHCreateDataObject.restype = ctypes.c_long
        iid_data_object =(ctypes.c_ubyte * 16).from_buffer_copy(
            (0x0000010E).to_bytes(4, "little") + bytes(4) + bytes((0xC0, 0, 0, 0, 0, 0, 0, 0x46))
        )

        root = tk.Tk()
        root.withdraw()
        layer = tk.Toplevel(root)
        layer.withdraw()
        cleanups = []
        delivered: list[list[str]] = []
        full = parent = data = None
        with TemporaryDirectory() as temp_dir:
            clip = Path(temp_dir) / "clip.mp4"
            clip.write_bytes(b"\x00")
            try:
                root.update_idletasks()
                cleanups.append(_install_windows_file_drop(root, delivered.append))
                cleanups.append(_install_windows_file_drop(layer, lambda _files: None))
                self.assertTrue(all(getattr(c, "_registered", False) for c in cleanups))

                full = ctypes.c_void_p()
                self.assertEqual(shell32.SHParseDisplayName(str(clip), None, ctypes.byref(full), 0, None), 0)
                parent = shell32.ILClone(full)
                shell32.ILRemoveLastID(parent)
                child = ctypes.c_void_p(shell32.ILFindLastID(full))
                data = ctypes.c_void_p()
                self.assertEqual(
                    shell32.SHCreateDataObject(
                        parent, 1, ctypes.byref(child), None, ctypes.byref(iid_data_object), ctypes.byref(data)
                    ),
                    0,
                )

                state = cleanups[0]._drop_state
                target_ptr, pending, drop = state[2], state[3], state[-1]
                effect = wintypes.DWORD(1)
                hr = drop(target_ptr.value, data.value, 0, 0, ctypes.pointer(effect))
                pending.drain()

                self.assertEqual(hr, 0)
                self.assertEqual(delivered, [[str(clip)]])
            finally:
                if data:
                    release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(
                        ctypes.c_void_p.from_address(
                            ctypes.c_void_p.from_address(data.value).value + 2 * ctypes.sizeof(ctypes.c_void_p)
                        ).value
                    )
                    release(data.value)
                for pidl in (parent, full.value if full else None):
                    if pidl:
                        shell32.ILFree(pidl)
                for cleanup in reversed(cleanups):
                    cleanup()
                root.destroy()

    def test_drop_install_failure_returns_a_safe_cleanup(self) -> None:
        class BrokenWidget:
            def update_idletasks(self) -> None:
                raise RuntimeError("no native window")

            def winfo_id(self) -> int:
                return 0

        with patch.object(usage_float_module, "_log_exception"):
            cleanup = _install_windows_file_drop(BrokenWidget(), lambda _files: None)

        self.assertTrue(callable(cleanup))
        cleanup()

    def test_tk_callback_exception_is_logged_without_reraise(self) -> None:
        with TemporaryDirectory() as temp_dir:
            log_parent = Path(temp_dir)
            with patch.object(usage_float_module, "CONFIG_PATH", log_parent / "config.json"):
                try:
                    raise RuntimeError("callback exploded")
                except RuntimeError:
                    exc, val, tb = sys.exc_info()
                    _report_tk_callback_exception(exc, val, tb)

            logged = (log_parent / "error.log").read_text(encoding="utf-8")

        self.assertIn("tk callback", logged)
        self.assertIn("callback exploded", logged)

    def test_directory_weight_controls_the_first_session_item(self) -> None:
        files = [Path("low") / "still.png", Path("high") / "opening.jpg"]
        weights = {
            _wallpaper_path_key(Path("low")): 10,
            _wallpaper_path_key(Path("high")): 20,
        }

        ordered, start_percent = _randomize_wallpaper_session(
            files,
            self.FixedRandom("still.png", percent=25),
            folder_weights=weights,
        )

        self.assertEqual(ordered[0].parent.name, "high")
        self.assertIsNone(start_percent)

    def test_pending_weight_text_is_committed_without_focus_change(self) -> None:
        folder = Path("media") / "long directory"
        key = _wallpaper_path_key(folder)

        committed = _merge_wallpaper_weight_values(
            {key: 10},
            {key: "37"},
        )
        invalid = _merge_wallpaper_weight_values(
            committed,
            {key: "not a number"},
        )

        self.assertEqual(committed[key], 37)
        self.assertEqual(invalid[key], 37)

    def test_large_directory_weights_are_kept_and_clamped_at_one_million(self) -> None:
        keys = [_wallpaper_path_key(Path("weights") / name) for name in ("a", "b", "c", "d", "e")]
        large = {keys[0]: 500, keys[1]: 50000, keys[2]: 1000000}

        self.assertEqual(_normalize_wallpaper_weights(large), large)
        self.assertEqual(
            _merge_wallpaper_weight_values({}, {k: str(v) for k, v in large.items()}),
            large,
        )

        clamped = _merge_wallpaper_weight_values(
            large,
            {keys[3]: "-5", keys[4]: "1000001"},
        )
        self.assertEqual(clamped[keys[3]], 0)
        self.assertEqual(clamped[keys[4]], 1_000_000)
        for key, weight in large.items():
            self.assertEqual(clamped[key], weight)
        self.assertEqual(
            _normalize_wallpaper_weights({keys[3]: -1, keys[4]: 5_000_000}),
            {keys[3]: 0, keys[4]: 1_000_000},
        )

    def test_large_directory_weight_wins_the_weighted_draw(self) -> None:
        files = [Path("big") / "big.png", Path("small") / "small.png"]
        weights = {
            _wallpaper_path_key(Path("big")): 1_000_000,
            _wallpaper_path_key(Path("small")): 10,
        }

        # A draw at 105 lands in "big" only when its weight exceeds 105.
        ordered, _start = _randomize_wallpaper_session(
            files,
            self.FixedRandom("big.png", percent=105),
            folder_weights=weights,
            random_mode=WALLPAPER_RANDOM_MODE_DIRECTORY,
        )

        self.assertEqual({path.parent.name for path in ordered}, {"big"})

    def test_weight_spinbox_holds_one_million_without_scientific_notation(self) -> None:
        import tkinter as tk

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        root.withdraw()
        try:
            variable = tk.StringVar(root, value="10")
            spinbox = tk.Spinbox(
                root,
                from_=WALLPAPER_DIR_WEIGHT_MIN,
                to=WALLPAPER_DIR_WEIGHT_MAX,
                width=WALLPAPER_DIR_WEIGHT_SPINBOX_WIDTH,
                textvariable=variable,
            )
            self.assertGreaterEqual(int(spinbox.cget("width")), 7)
            self.assertEqual(float(spinbox.cget("to")), 1_000_000)
            for value in ("50000", "1000000"):
                variable.set(value)
                root.update_idletasks()
                self.assertEqual(spinbox.get(), value)
                self.assertNotIn("e", spinbox.get().lower())
            spinbox.invoke("buttonup")
            self.assertEqual(spinbox.get(), "1000000")
        finally:
            root.destroy()

    def test_close_commits_weights_before_other_settings_handlers(self) -> None:
        calls: list[str] = []

        _commit_wallpaper_settings_before_close(
            lambda: calls.append("weights"),
            lambda: calls.append("other"),
        )

        self.assertEqual(calls, ["weights", "other"])

    def test_single_directory_mode_keeps_the_session_in_the_selected_directory(self) -> None:
        files = [
            Path("low") / "a.png",
            Path("low") / "b.jpg",
            Path("high") / "c.png",
            Path("high") / "d.jpg",
        ]
        weights = {
            _wallpaper_path_key(Path("low")): 10,
            _wallpaper_path_key(Path("high")): 20,
        }

        ordered, _start = _randomize_wallpaper_session(
            files,
            self.FixedRandom("a.png", percent=25),
            folder_weights=weights,
            random_mode=WALLPAPER_RANDOM_MODE_DIRECTORY,
        )

        self.assertEqual(len(ordered), 2)
        self.assertEqual({path.parent.name for path in ordered}, {"high"})

    def test_global_mode_keeps_media_from_every_directory(self) -> None:
        files = [Path("one") / "a.png", Path("two") / "b.jpg"]

        ordered, _start = _randomize_wallpaper_session(
            files,
            self.FixedRandom("a.png", percent=5),
            folder_weights={},
            random_mode=WALLPAPER_RANDOM_MODE_GLOBAL,
        )

        self.assertEqual({path.parent.name for path in ordered}, {"one", "two"})

    def test_mpv_command_embeds_loops_and_uses_low_overhead_options(self) -> None:
        command = _build_mpv_wallpaper_command(
            Path(r"C:\tools\mpv.exe"),
            0x1_0000_0042,
            Path(r"C:\cache\wallpaper.m3u8"),
            image_seconds=12,
            first_file=Path(r"D:\media\opening.mp4"),
            start_percent=42.5,
            ipc_pipe=r"\\.\pipe\usage-float-test",
            paused=True,
        )

        self.assertIn("--wid=66", command)
        self.assertIn("--hwdec=auto-safe", command)
        self.assertIn("--profile=fast", command)
        self.assertIn("--mute=yes", command)
        self.assertNotIn("--no-audio", command)
        self.assertIn("--cache=yes", command)
        self.assertIn("--cache-secs=2", command)
        self.assertIn("--demuxer-readahead-secs=2", command)
        self.assertIn("--demuxer-max-bytes=16MiB", command)
        self.assertIn("--prefetch-playlist=yes", command)
        self.assertIn("--input-default-bindings=no", command)
        self.assertIn("--input-vo-keyboard=yes", command)
        self.assertIn("--input-cursor=yes", command)
        self.assertIn("--input-builtin-dragging=no", command)
        self.assertIn("--drag-and-drop=insert-next", command)
        self.assertTrue(any(item.startswith("--script=") for item in command))
        self.assertIn("--loop-playlist=inf", command)
        self.assertIn("--image-display-duration=12", command)
        self.assertIn("--pause=yes", command)
        self.assertIn(
            r"--input-ipc-server=\\.\pipe\usage-float-test",
            command,
        )
        self.assertIn("--start=42.50%", command)
        self.assertLess(command.index("--{"), command.index("--start=42.50%"))
        self.assertLess(command.index("--start=42.50%"), command.index("--}"))

    def test_session_randomizer_leaves_playback_progress_to_mpv_policy(self) -> None:
        files = [Path("still.png"), Path("clip.mp4"), Path("other.jpg")]

        video_order, video_start = _randomize_wallpaper_session(
            files,
            self.FixedRandom("clip.mp4"),
        )
        image_order, image_start = _randomize_wallpaper_session(
            files,
            self.FixedRandom("still.png"),
        )

        self.assertEqual(video_order[0].name, "clip.mp4")
        self.assertIsNone(video_start)
        self.assertEqual(image_order[0].name, "still.png")
        self.assertIsNone(image_start)

    def test_audio_can_be_disabled_for_wallpaper_sessions(self) -> None:
        command = _build_mpv_wallpaper_command(
            Path(r"C:\tools\mpv.exe"),
            42,
            None,
            first_file=Path(r"D:\media\silent.mp4"),
            audio_enabled=False,
        )

        self.assertIn("--no-audio", command)
        self.assertNotIn("--mute=yes", command)


class DoubleCtrlDetectorTests(unittest.TestCase):
    @staticmethod
    def tap(
        detector: _DoubleCtrlDetector,
        pressed_at: float,
        *,
        used: bool = False,
    ) -> bool:
        detector.update(True, False, pressed_at)
        if used:
            detector.update(True, True, pressed_at + 0.01)
        return detector.update(False, False, pressed_at + 0.05)

    def test_two_quick_clean_ctrl_taps_toggle(self) -> None:
        detector = _DoubleCtrlDetector(interval_seconds=0.45)

        self.assertFalse(self.tap(detector, 1.0))
        self.assertTrue(self.tap(detector, 1.25))

    def test_slow_or_modified_ctrl_taps_do_not_toggle(self) -> None:
        detector = _DoubleCtrlDetector(interval_seconds=0.45)

        self.assertFalse(self.tap(detector, 1.0))
        self.assertFalse(self.tap(detector, 1.8))
        self.assertFalse(self.tap(detector, 2.0, used=True))
        self.assertFalse(self.tap(detector, 2.2))
        self.assertTrue(self.tap(detector, 2.4))

    def test_sticky_ime_state_key_does_not_turn_ctrl_into_a_combo(self) -> None:
        def ime_only(vk: int) -> int:
            return 0x8000 if vk == 0x19 else 0

        def real_ctrl_c(vk: int) -> int:
            return 0x8000 if vk in (0x19, 0x43) else 0

        self.assertFalse(_other_shortcut_key_down(ime_only))
        self.assertTrue(_other_shortcut_key_down(real_ctrl_c))

    def test_three_clean_taps_toggle_when_count_is_three(self) -> None:
        detector = _DoubleCtrlDetector(interval_seconds=0.45, tap_count=3)
        self.assertFalse(self.tap(detector, 1.0))
        self.assertFalse(self.tap(detector, 1.2))
        self.assertTrue(self.tap(detector, 1.4))

    def test_combo_fires_once_on_press_and_not_while_held(self) -> None:
        detector = usage_float_module._ComboKeyDetector()
        self.assertTrue(detector.update(True))
        self.assertFalse(detector.update(True))
        self.assertFalse(detector.update(False))
        self.assertTrue(detector.update(True))


class RemainingTimeTests(unittest.TestCase):
    def test_day_and_hour_segments_have_one_space(self) -> None:
        now = datetime(2026, 8, 24, tzinfo=timezone.utc)

        self.assertEqual(
            format_remaining((now + timedelta(days=3, hours=8)).isoformat(), now),
            "3d 8h",
        )
        self.assertEqual(
            format_remaining((now + timedelta(hours=3, minutes=31)).isoformat(), now),
            "3h 31m",
        )


class FakeWindow:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, float]] = []

    def attributes(self, name: str, value: float) -> None:
        self.calls.append((name, value))
        if self.fail:
            raise RuntimeError("layer update failed")


class OpacityTests(unittest.TestCase):
    def test_clamp_opacity_normalizes_invalid_and_out_of_range_values(self) -> None:
        self.assertEqual(_clamp_opacity(-1, BG_OPACITY_DEFAULT), 5)
        self.assertEqual(_clamp_opacity(140, BG_OPACITY_DEFAULT), 100)
        self.assertEqual(_clamp_opacity("42", BG_OPACITY_DEFAULT), 42)
        self.assertEqual(_clamp_opacity(None, BG_OPACITY_DEFAULT), BG_OPACITY_DEFAULT)

    def test_plate_and_text_receive_independent_opacity_values(self) -> None:
        text = FakeWindow()
        plate = FakeWindow()

        _apply_layer_opacities(text, plate, 20, 85)
        _apply_layer_opacities(text, plate, 60, 85)

        self.assertEqual(plate.calls, [("-alpha", 0.2), ("-alpha", 0.6)])
        self.assertEqual(text.calls, [("-alpha", 0.85), ("-alpha", 0.85)])

    def test_single_window_fallback_never_applies_plate_opacity_to_text(self) -> None:
        text = FakeWindow()

        _apply_layer_opacities(text, None, 15, 90)

        self.assertEqual(text.calls, [("-alpha", 0.9)])

    def test_plate_failure_does_not_block_text_preview_or_restack(self) -> None:
        text = FakeWindow()
        plate = FakeWindow(fail=True)
        restacks: list[bool] = []

        _apply_layer_opacities(
            text,
            plate,
            35,
            70,
            restack=lambda: restacks.append(True),
        )

        self.assertEqual(text.calls, [("-alpha", 0.7)])
        self.assertEqual(restacks, [True])

    def test_invalid_values_fall_back_per_layer(self) -> None:
        text = FakeWindow()
        plate = FakeWindow()

        _apply_layer_opacities(text, plate, object(), object())

        self.assertEqual(plate.calls, [("-alpha", BG_OPACITY_DEFAULT / 100)])
        self.assertEqual(text.calls, [("-alpha", TEXT_OPACITY_DEFAULT / 100)])


class RefreshControlTests(unittest.TestCase):
    def test_relative_time_and_refresh_icon_are_one_label(self) -> None:
        self.assertEqual(_format_refresh_control(100, False, now=142), "42 秒前  ↻")

    def test_refreshing_state_stays_in_the_same_control(self) -> None:
        self.assertEqual(_format_refresh_control(100, True, now=142), "更新中…  ↻")

    def test_never_refreshed_state_is_still_actionable(self) -> None:
        self.assertEqual(_format_refresh_control(None, False, now=142), "尚未更新  ↻")

    def test_transparent_padding_uses_the_same_click_target(self) -> None:
        hitbox = (4, 8, 84, 32)

        self.assertTrue(_point_in_box(4, 8, hitbox))
        self.assertTrue(_point_in_box(83, 31, hitbox))
        self.assertFalse(_point_in_box(84, 31, hitbox))
        self.assertFalse(_point_in_box(83, 32, hitbox))
        self.assertFalse(_point_in_box(20, 20, None))


class CompactLayoutTests(unittest.TestCase):
    def test_row_height_keeps_only_compact_safety_margin(self) -> None:
        self.assertEqual(_compact_row_height(16, 9), 18)
        self.assertEqual(_compact_row_height(21, 12), 23)

    def test_fixed_height_is_ignored_when_resizing_is_disabled(self) -> None:
        self.assertIsNone(_effective_card_height(192, False))
        self.assertEqual(_effective_card_height(192, True), 192)
        self.assertIsNone(_effective_card_height(None, True))


class AuxiliaryPanelTests(unittest.TestCase):
    @staticmethod
    def monitor(
        device: str,
        width: int,
        height: int,
        *,
        primary: bool = False,
        x: int = 0,
        y: int = 0,
        dpi: int = 96,
        monitor_id: str = "",
    ) -> MonitorInfo:
        return MonitorInfo(
            device=device,
            name="Test display",
            x=x,
            y=y,
            width=width,
            height=height,
            work_x=x,
            work_y=y,
            work_width=width,
            work_height=height,
            monitor_id=monitor_id,
            dpi_x=dpi,
            dpi_y=dpi,
            primary=primary,
        )

    def test_first_use_prefers_the_smallest_secondary_display(self) -> None:
        monitors = [
            self.monitor(r"\\.\DISPLAY1", 2560, 1440, primary=True),
            self.monitor(r"\\.\DISPLAY2", 2560, 1440, x=2560),
            self.monitor(r"\\.\DISPLAY3", 960, 640, y=1440),
        ]

        selected = _choose_panel_monitor(monitors, None)

        self.assertIsNotNone(selected)
        self.assertEqual(selected.device, r"\\.\DISPLAY3")

    def test_disconnected_persisted_panel_does_not_cover_the_primary(self) -> None:
        monitors = [self.monitor(r"\\.\DISPLAY1", 2560, 1440, primary=True)]

        self.assertIsNone(_choose_panel_monitor(monitors, r"\\.\DISPLAY3"))

    def test_hardware_identity_survives_windows_display_renumbering(self) -> None:
        panel_id = r"MONITOR\RTK2555\instance-2"
        monitors = [
            self.monitor(r"\\.\DISPLAY1", 2560, 1440, primary=True),
            self.monitor(
                r"\\.\DISPLAY2",
                960,
                640,
                x=-960,
                monitor_id=panel_id,
            ),
        ]

        selected = _choose_panel_monitor(
            monitors,
            r"\\.\DISPLAY3",
            r"MONITOR\RTK2555\old-instance",
        )

        self.assertIsNotNone(selected)
        self.assertEqual(selected.device, r"\\.\DISPLAY2")

    def test_panel_layout_uses_two_columns_on_the_960_by_640_display(self) -> None:
        self.assertEqual(_panel_grid_shape(5, 960, 640), (2, 3))
        self.assertEqual(_panel_grid_shape(5, 640, 960), (1, 5))
        metrics = _panel_metrics(960, 640, 5, 96)
        self.assertEqual((metrics.columns, metrics.rows), (2, 3))
        self.assertEqual(metrics.value_points, 48)
        self.assertEqual(metrics.title_points, 28)
        self.assertEqual(metrics.meta_points, 24)
        self.assertEqual(metrics.footer_points, 20)

    def test_panel_type_shrinks_when_a_fourth_row_is_needed(self) -> None:
        metrics = _panel_metrics(960, 640, 7, 96)
        self.assertEqual((metrics.columns, metrics.rows), (2, 4))
        self.assertLess(metrics.title_points, 28)
        self.assertLess(metrics.value_points, 48)
        self.assertEqual(metrics.footer_points, 20)

    def test_changed_values_reuse_the_panel_tiles(self) -> None:
        # Values live on the tiles' labels; only the tile set forces a rebuild,
        # which blanks the dedicated screen for a frame.
        rows = [("codex", True), ("claude 5h", True), ("api-proxy", True)]
        key = _panel_layout_key(2, 3, 21, 8, rows)

        self.assertEqual(key, _panel_layout_key(2, 3, 21, 8, iter(rows)))
        self.assertNotEqual(key, _panel_layout_key(2, 3, 21, 8, rows[:2]))
        self.assertNotEqual(
            key,
            _panel_layout_key(2, 3, 21, 8, [("codex", True), ("claude 5h", False), ("api-proxy", True)]),
        )
        # A Magpie pool that gains an account needs one more bar in its tile.
        self.assertNotEqual(
            _panel_layout_key(2, 3, 21, 8, [("claude-2 7d×2", 2)]),
            _panel_layout_key(2, 3, 21, 8, [("claude-2 7d×2", 3)]),
        )

    def test_monitor_label_and_negative_tk_geometry_are_stable(self) -> None:
        monitor = self.monitor(r"\\.\DISPLAY3", 960, 640, x=-960, dpi=144)

        self.assertEqual(_monitor_label(monitor), "显示器 3 · 960×640 · 150%")
        self.assertEqual(_tk_geometry(960, 640, -960, 0), "960x640-960+0")


class CodexResetCardTests(unittest.TestCase):
    LIST_URL = usage_float_module.CODEX_RESET_CARDS_URL
    CONSUME_URL = usage_float_module.CODEX_RESET_CONSUME_URL

    @staticmethod
    def iso(days: float) -> str:
        return (
            datetime.now(timezone.utc) + timedelta(days=days)
        ).isoformat().replace("+00:00", "Z")

    def test_cards_are_sorted_by_usability_then_soonest_expiry(self) -> None:
        payload = {
            "credits": [
                {"id": "spent", "status": "redeemed", "expires_at": self.iso(1)},
                {"id": "late", "status": "available", "expires_at": self.iso(20)},
                {"id": "soon", "status": "available", "expires_at": self.iso(2)},
            ],
            "available_count": 2,
        }
        with patch.object(
            usage_float_module,
            "codex_authorized_json",
            return_value=(200, payload),
        ):
            cards, error = fetch_codex_reset_cards()

        self.assertIsNone(error)
        self.assertEqual([card.card_id for card in cards], ["soon", "late", "spent"])
        self.assertEqual([card.usable for card in cards], [True, True, False])

    def test_epoch_and_camel_case_payloads_are_both_accepted(self) -> None:
        granted = datetime(2026, 8, 1, 12, 0, tzinfo=timezone.utc)
        payload = {
            "credits": [
                {
                    "creditId": "camel",
                    "status": "AVAILABLE",
                    "resetType": "codex",
                    "grantedAt": granted.timestamp(),
                    "expiresAt": (granted + timedelta(days=30)).timestamp(),
                }
            ]
        }
        with patch.object(
            usage_float_module,
            "codex_authorized_json",
            return_value=(200, payload),
        ):
            cards, error = fetch_codex_reset_cards()

        self.assertIsNone(error)
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual(card.card_id, "camel")
        self.assertTrue(card.usable)
        self.assertEqual(card.reset_type, "codex")
        self.assertEqual(usage_float_module.parse_iso(card.granted_at), granted)

    def test_missing_credential_and_http_failures_report_distinct_errors(self) -> None:
        with patch.object(
            usage_float_module, "codex_authorized_json", return_value=(0, None)
        ):
            cards, error = fetch_codex_reset_cards()
        self.assertEqual(cards, [])
        self.assertEqual(error, "未找到可用的 Codex 登录凭证")

        with patch.object(
            usage_float_module,
            "codex_authorized_json",
            return_value=(403, {"detail": "not eligible"}),
        ):
            cards, error = fetch_codex_reset_cards()
        self.assertEqual(cards, [])
        self.assertIn("HTTP 403", error or "")
        self.assertIn("not eligible", error or "")

    def test_consume_posts_the_credit_id_with_a_dedupe_key(self) -> None:
        seen: dict[str, object] = {}

        def fake_call(url, *, home=None, method="GET", body=None):
            seen["url"] = url
            seen["home"] = home
            seen["method"] = method
            seen["body"] = body
            return 200, {"windows_reset": True}

        with patch.object(usage_float_module, "codex_authorized_json", fake_call):
            ok, message = consume_codex_reset_card("card-1", request_id="fixed")

        self.assertTrue(ok)
        self.assertIn("已使用", message)
        self.assertEqual(seen["url"], self.CONSUME_URL)
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["home"], usage_float_module.CODEX_HOME)
        self.assertEqual(
            seen["body"], {"credit_id": "card-1", "redeem_request_id": "fixed"}
        )

    def test_each_consume_call_generates_its_own_dedupe_key(self) -> None:
        keys: list[str] = []

        def fake_call(url, *, home=None, method="GET", body=None):
            keys.append((body or {}).get("redeem_request_id"))
            return 200, None

        with patch.object(usage_float_module, "codex_authorized_json", fake_call):
            consume_codex_reset_card("card-1")
            consume_codex_reset_card("card-1")

        self.assertEqual(len(keys), 2)
        self.assertTrue(all(keys))
        self.assertNotEqual(keys[0], keys[1])

    def test_consume_failure_surfaces_the_backend_message(self) -> None:
        with patch.object(
            usage_float_module,
            "codex_authorized_json",
            return_value=(409, {"error": {"message": "already redeemed"}}),
        ):
            ok, message = consume_codex_reset_card("card-1")

        self.assertFalse(ok)
        self.assertIn("already redeemed", message)

    def test_display_rows_carry_the_provider_id_that_gates_the_click(self) -> None:
        providers = [
            ProviderUsage(
                provider_id="codex",
                display_name="codex",
                windows=[UsageWindow(id="usage", label="codex", used_pct=68.0)],
            ),
            ProviderUsage(
                provider_id="grok",
                display_name="grok",
                available=False,
                error="更新失败",
            ),
        ]

        rows = iter_display_rows(providers)

        self.assertEqual([row.provider_id for row in rows], ["codex", "grok"])


class CodexMultiAccountTests(unittest.TestCase):
    """A second Codex account is a second CODEX_HOME, never a shared default."""

    def _account(self, provider_id: str, home: Path) -> object:
        return usage_float_module.CodexAccount(provider_id, provider_id, home)

    def test_usage_is_read_from_the_account_home_and_labelled_with_its_id(self) -> None:
        seen: dict[str, object] = {}

        def fake_call(url, *, home=None, method="GET", body=None):
            seen["home"] = home
            return 200, {
                "plan_type": "pro",
                "rate_limit": {"primary_window": {"used_percent": 83.0}},
            }

        account = self._account("codex-2", Path("/tmp/.codex-2"))
        with patch.object(usage_float_module, "codex_authorized_json", fake_call):
            with patch.object(usage_float_module, "cache_put_provider", lambda _p: None):
                usage = usage_float_module.fetch_codex_usage(account)

        self.assertEqual(seen["home"], Path("/tmp/.codex-2"))
        self.assertEqual(usage.provider_id, "codex-2")
        self.assertEqual(usage.display_name, "codex-2")
        self.assertAlmostEqual(usage.windows[0].used_pct, 83.0)

    def test_a_failed_second_account_does_not_borrow_the_first_ones_identity(self) -> None:
        account = self._account("codex-2", Path("/tmp/.codex-2"))
        with patch.object(
            usage_float_module, "codex_authorized_json", return_value=(0, None)
        ):
            usage = usage_float_module.fetch_codex_usage(account)

        self.assertEqual(usage.provider_id, "codex-2")
        self.assertFalse(usage.available)

    def test_a_provider_without_credentials_is_dropped_rather_than_shown_failed(
        self,
    ) -> None:
        with TemporaryDirectory() as temp_dir:
            signed_in = Path(temp_dir) / "signed-in"
            signed_in.mkdir()
            (signed_in / "auth.json").write_text(
                json.dumps({"tokens": {"access_token": "t"}}), encoding="utf-8"
            )
            accounts = (
                usage_float_module.CodexAccount("codex", "codex", signed_in),
                usage_float_module.CodexAccount(
                    "codex-2", "codex-2", Path(temp_dir) / "missing"
                ),
            )
            with patch.object(usage_float_module, "CODEX_ACCOUNTS", accounts), patch.object(
                usage_float_module,
                "CODEX_ACCOUNT_BY_ID",
                {a.provider_id: a for a in accounts},
            ):
                self.assertTrue(usage_float_module.provider_available("codex"))
                self.assertFalse(usage_float_module.provider_available("codex-2"))
                self.assertEqual(
                    usage_float_module.active_providers(["codex", "codex-2"]),
                    ["codex"],
                )

    def test_codex_2_is_slotted_under_codex_not_appended_after_grok(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                json.dumps({"providers": ["claude", "codex", "grok"]}), encoding="utf-8"
            )
            with patch.object(usage_float_module, "CONFIG_PATH", config_path), \
                    patch.object(usage_float_module, "discover_claude_homes", return_value={"claude": Path(temp_dir)}):
                config = usage_float_module.load_config()
                # The shipped list adds no row; the second account's rows join when it is present.
                self.assertEqual(config["provider_order"], ["claude:fable", "claude:7d", "claude:5h", "codex:7d", "codex:5h", "grok"])
                self.assertTrue(usage_float_module.adopt_present_rows(config, ["codex-2:7d", "codex-2:5h"]))

        self.assertEqual(
            config["providers"],
            ["claude:fable", "claude:7d", "claude:5h", "codex:7d", "codex:5h", "codex-2:7d", "codex-2:5h", "grok"],
        )
        self.assertEqual(
            config["provider_order"],
            ["claude:fable", "claude:7d", "claude:5h", "codex:7d", "codex:5h", "codex-2:7d", "codex-2:5h", "grok"],
        )
        self.assertEqual(config["disabled_providers"], [])

    def test_redeeming_targets_the_clicked_account_home(self) -> None:
        seen: dict[str, object] = {}

        def fake_call(url, *, home=None, method="GET", body=None):
            seen["home"] = home
            return 200, None

        with patch.object(usage_float_module, "codex_authorized_json", fake_call):
            consume_codex_reset_card("card-1", home=Path("/tmp/.codex-2"))

        self.assertEqual(seen["home"], Path("/tmp/.codex-2"))


class AntigravityUsageTests(unittest.TestCase):
    @staticmethod
    def report(buckets=None):
        if buckets is None:
            buckets = [
                {"id": "gemini-weekly", "remaining_fraction": 0.8, "reset_time": "2026-10-15T16:06:07Z"},
                {"id": "gemini-5h", "remaining_fraction": 0.25, "reset_time": "2026-10-09T05:03:30Z"},
                {"id": "3p-weekly", "remaining_fraction": 0.99, "reset_time": "2026-10-15T16:06:23Z"},
                {"id": "3p-5h", "remaining_fraction": 1, "reset_time": "2026-10-09T06:55:50Z"},
            ]
        return {
            "status": "SUCCESS", "num_turns": 0,
            "command": {"name": "usage", "data": {"groups": [{"name": "quota", "buckets": buckets}]}},
        }

    def test_four_quotas_show_used_percent_and_real_reset_times(self) -> None:
        windows = usage_float_module._parse_antigravity_usage(self.report())
        self.assertEqual([w.label for w in windows], ["gemini 7d", "gemini 5h", "claude 7d", "claude 5h"])
        for window, expected in zip(windows, [20, 75, 1, 0]):
            self.assertAlmostEqual(window.used_pct, expected)
        self.assertEqual(windows[0].resets_at, "2026-10-15T16:06:07Z")

    def test_weekly_only_account_does_not_invent_five_hour_windows(self) -> None:
        windows = usage_float_module._parse_antigravity_usage(self.report([
            {"id": "gemini-weekly", "remaining_fraction": 0, "reset_time": "invalid"},
        ]))
        provider = ProviderUsage("antigravity", "agy", windows=windows)
        rows = iter_display_rows([provider], ["antigravity"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].title, "agy gemini 7d")
        self.assertEqual(rows[0].used_pct, 100)
        self.assertIsNone(rows[0].resets_at)
        self.assertFalse(row_opens_reset_ui(rows[0]))

    def test_invalid_and_disabled_buckets_do_not_become_quotas(self) -> None:
        for fraction in (None, True, "0.5", float("nan"), float("inf"), -0.1, 1.1):
            with self.subTest(fraction=fraction), self.assertRaises(ValueError):
                usage_float_module._parse_antigravity_usage(self.report([
                    {"id": "gemini-5h", "remaining_fraction": fraction},
                ]))
        for bucket in (
            {"id": "unknown", "remaining_fraction": 0.5},
            {"id": "gemini-5h", "remaining_fraction": 0.5, "disabled": True},
        ):
            with self.subTest(bucket=bucket), self.assertRaises(ValueError):
                usage_float_module._parse_antigravity_usage(self.report([bucket]))

    def test_prose_or_inference_response_is_not_a_quota_report(self) -> None:
        invalid = [None, {"status": "ERROR"}, {"status": "SUCCESS", "response": "99% remaining"}]
        other_command = self.report()
        other_command["command"]["name"] = "models"
        invalid.append(other_command)
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                usage_float_module._parse_antigravity_usage(payload)

    def test_installer_location_is_found_without_path_entry(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "agy" / "bin" / "agy.exe"
            binary.parent.mkdir(parents=True)
            binary.touch()
            with patch.dict(os.environ, {"LOCALAPPDATA": directory}, clear=True), patch.object(
                usage_float_module.shutil, "which", return_value=None
            ), patch.object(usage_float_module, "HOME", root):
                self.assertEqual(usage_float_module.find_antigravity_cli(), binary)
                for override in ("", str(root / "missing.exe")):
                    with patch.dict(os.environ, {"ANTIGRAVITY_CLI_PATH": override}):
                        self.assertIsNone(usage_float_module.find_antigravity_cli())

    def test_cli_receives_the_system_proxy_unless_a_proxy_variable_is_set(self) -> None:
        system = {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"}
        with patch.dict(os.environ, {}, clear=True), patch.object(
            usage_float_module.urllib.request, "getproxies", return_value=system
        ):
            env = usage_float_module._antigravity_env()
            self.assertEqual((env["HTTPS_PROXY"], env["HTTP_PROXY"]), (system["https"], system["http"]))
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://own:1"}, clear=True), patch.object(
            usage_float_module.urllib.request, "getproxies", return_value=system
        ):
            env = usage_float_module._antigravity_env()
            self.assertEqual(env["HTTPS_PROXY"], "http://own:1")
            self.assertNotIn("HTTP_PROXY", env)
        with patch.dict(os.environ, {}, clear=True), patch.object(
            usage_float_module.urllib.request, "getproxies", return_value={}
        ):
            self.assertNotIn("HTTPS_PROXY", usage_float_module._antigravity_env())

    def test_old_or_unknown_cli_never_receives_usage_as_a_prompt(self) -> None:
        for version in ("1.1.10", "1.0.99", "unknown"):
            with self.subTest(version=version), patch.object(
                usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")
            ), patch.object(usage_float_module, "_run_antigravity_cli", return_value=version) as run:
                result = usage_float_module.fetch_antigravity_usage()
                self.assertFalse(result.available)
                self.assertEqual(result.error, "更新失败")
                self.assertEqual([call.args[1] for call in run.call_args_list], [["--version"]])

    def test_live_schema_fetch_is_cached_and_expands_in_settings_order(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            usage_float_module, "CACHE_PATH", Path(directory) / "cache.json"
        ), patch.object(usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")), patch.object(
            usage_float_module, "_run_antigravity_cli", side_effect=["1.3.2", json.dumps(self.report())]
        ) as run:
            fetched = usage_float_module.collect_local_usage(list(usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS))
            self.assertEqual(len(fetched), 1)
            self.assertEqual(run.call_count, 2)  # version + one quota query for all four rows
            self.assertTrue(fetched[0].available)
            self.assertIsNotNone(usage_float_module.cache_get_provider("antigravity"))
            self.assertEqual(run.call_args_list[-1].args[1], ["-p", "/usage", "--output-format", "json"])
        providers = [ProviderUsage("codex", "codex", windows=[UsageWindow("five_hour", "5h", 10)]), *fetched]
        rows = iter_display_rows(providers, ["antigravity", "codex"])
        self.assertEqual([row.title for row in rows], [
            "agy gemini 7d", "agy gemini 5h", "agy claude 7d", "agy claude 5h", "codex",
        ])
        self.assertEqual(iter_display_rows(providers, ["codex"])[0].title, "codex")
        self.assertEqual(len(iter_display_rows(providers, ["codex"])), 1)

    def test_settings_scan_has_four_independent_entries(self) -> None:
        items = list(usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS)
        self.assertEqual(items, [
            "antigravity:gemini-weekly", "antigravity:gemini-5h",
            "antigravity:3p-weekly", "antigravity:3p-5h",
        ])
        with patch.object(usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")):
            scanned = usage_float_module.scan_providers(items, items)
            rows = [row for row in scanned if row["id"] in items]
            self.assertTrue(all(row["available"] for row in rows))
            self.assertEqual(usage_float_module.active_providers(items), items)
        self.assertEqual([row["label"] for row in rows], [
            "agy gemini 7d", "agy gemini 5h", "agy claude 7d", "agy claude 5h",
        ])
        with patch.object(usage_float_module, "find_antigravity_cli", return_value=None):
            self.assertEqual(usage_float_module.active_providers(items), [])

    def test_legacy_group_keeps_its_position_and_disabled_state(self) -> None:
        items = list(usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS)
        for disabled in ([], ["antigravity"]):
            with self.subTest(disabled=disabled):
                order, enabled, hidden = usage_float_module.resolve_provider_config(
                    ["grok", "codex"] if disabled else ["grok", "antigravity", "codex"],
                    disabled, ["grok", "antigravity", "codex"],
                )
                self.assertEqual(order[:7], ["grok", *items, "codex:7d", "codex:5h"])
                self.assertNotIn("antigravity", order)
                if disabled:
                    self.assertTrue(all(item in hidden and item not in enabled for item in items))
                else:
                    self.assertTrue(all(item in enabled for item in items))

    def test_individual_toggles_and_interleaved_order_survive_reload(self) -> None:
        items = list(usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS)
        enabled = [items[3], "codex:5h", items[0]]
        order = [*enabled, items[1], items[2], *[pid for pid in DEFAULT_PROVIDERS if pid not in ["codex:5h", *items, *usage_float_module.OPENCODE_GO_DISPLAY_ITEMS]]]
        disabled = [pid for pid in order if pid not in enabled]
        with TemporaryDirectory() as directory, patch.object(
            usage_float_module, "CONFIG_PATH", Path(directory) / "config.json"
        ):
            usage_float_module.save_config({"providers": enabled, "provider_order": order, "disabled_providers": disabled})
            config = usage_float_module.load_config()
        self.assertEqual(config["providers"], enabled)
        self.assertEqual(config["provider_order"], order)
        self.assertEqual(config["disabled_providers"], disabled)
        provider = ProviderUsage("antigravity", "agy", windows=usage_float_module._parse_antigravity_usage(self.report()))
        codex = ProviderUsage("codex", "codex", windows=[UsageWindow("five_hour", "5h", 10)])
        rows = iter_display_rows([codex, provider], config["providers"])
        self.assertEqual([row.title for row in rows], ["agy claude 5h", "codex", "agy gemini 7d"])
        moved = usage_float_module.move_provider(config["providers"], items[0], items[3])
        self.assertEqual([row.title for row in iter_display_rows([codex, provider], moved)], [
            "agy gemini 7d", "agy claude 5h", "codex",
        ])

    def test_shared_failure_uses_first_enabled_antigravity_row(self) -> None:
        failed = ProviderUsage("antigravity", "agy", available=False, error="更新失败")
        codex = ProviderUsage("codex", "codex", windows=[UsageWindow("five_hour", "5h", 10)])
        rows = iter_display_rows([failed, codex], ["codex", "antigravity:3p-5h", "antigravity:gemini-weekly"])
        self.assertEqual([row.title for row in rows], ["codex", "agy"])
        self.assertTrue(rows[1].failed)
        self.assertEqual(iter_display_rows([failed], ["codex"]), [])

    def test_timeout_and_login_failure_show_failure_instead_of_zero_usage(self) -> None:
        for error in (subprocess.TimeoutExpired("agy", 60), ValueError("login required")):
            with self.subTest(error=error), patch.object(
                usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")
            ), patch.object(usage_float_module, "_run_antigravity_cli", side_effect=error):
                result = usage_float_module.fetch_antigravity_usage()
                rows = iter_display_rows([result], ["antigravity"])
                self.assertTrue(rows[0].failed)
                self.assertIsNone(rows[0].used_pct)

    def test_a_read_that_used_its_whole_time_is_not_run_again(self) -> None:
        """Rule (fetch_antigravity_usage): the retry is for the token gap, which answers at once; a run that
        reached its time limit is waiting for a sign-in or a network, so it is reported and not repeated."""
        with TemporaryDirectory() as directory, patch.object(
            usage_float_module, "CACHE_PATH", Path(directory) / "cache.json"
        ), patch.object(
            usage_float_module, "ANTIGRAVITY_USAGE_RETRY_SECONDS", 0
        ), patch.object(
            usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")
        ), patch.object(
            usage_float_module, "_run_antigravity_cli", side_effect=[
                "1.3.2", subprocess.TimeoutExpired("agy", 60), AssertionError("run again"),
            ]
        ) as run:
            result = usage_float_module.fetch_antigravity_usage()

        self.assertFalse(result.available)
        self.assertEqual([call.args[1] for call in run.call_args_list], [
            ["--version"], ["-p", "/usage", "--output-format", "json"],
        ])

    @unittest.skipUnless(os.name == "nt", "the job object is the Windows form of the rule")
    def test_the_read_cannot_start_another_program(self) -> None:
        """Rule (_antigravity_windows_job): a background read never opens a sign-in page. agy opens it by
        starting a program, so the program the read runs is refused every start of another one."""
        attempt = "\n".join((
            "import subprocess, sys",
            "try:",
            '    subprocess.run([sys.executable, "-c", "pass"], check=True)',
            '    print("started")',
            "except OSError:",
            '    print("refused")',
        ))
        answer = usage_float_module._run_antigravity_cli(Path(sys.executable), ["-c", attempt], timeout=60)
        self.assertEqual(answer.strip(), "refused")

    def test_usage_failure_retries_once_and_keeps_the_second_result(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            usage_float_module, "CACHE_PATH", Path(directory) / "cache.json"
        ), patch.object(
            usage_float_module, "ANTIGRAVITY_USAGE_RETRY_SECONDS", 0
        ), patch.object(
            usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")
        ), patch.object(
            usage_float_module, "_run_antigravity_cli", side_effect=[
                "1.3.2", ValueError("Antigravity CLI query failed"), json.dumps(self.report()),
            ]
        ) as run, patch.object(usage_float_module.time, "sleep") as sleep:
            result = usage_float_module.fetch_antigravity_usage()
            cached = usage_float_module.cache_get_provider("antigravity")

        self.assertTrue(result.available)
        self.assertFalse(result.stale)
        self.assertEqual([window.label for window in result.windows], [
            "gemini 7d", "gemini 5h", "claude 7d", "claude 5h",
        ])
        self.assertIsNotNone(cached)
        self.assertEqual([call.args[1] for call in run.call_args_list], [
            ["--version"],
            ["-p", "/usage", "--output-format", "json"],
            ["-p", "/usage", "--output-format", "json"],
        ])
        sleep.assert_called_once_with(0)

    def test_repeated_usage_failure_shows_the_cached_read(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            usage_float_module, "CACHE_PATH", Path(directory) / "cache.json"
        ), patch.object(
            usage_float_module, "ANTIGRAVITY_USAGE_RETRY_SECONDS", 0
        ), patch.object(
            usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")
        ), patch.object(usage_float_module.time, "sleep") as sleep:
            good = ProviderUsage(
                "antigravity", "agy",
                windows=usage_float_module._parse_antigravity_usage(self.report()),
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )
            usage_float_module.cache_put_provider(good)
            with patch.object(
                usage_float_module, "_run_antigravity_cli", side_effect=[
                    "1.3.2", ValueError("Antigravity CLI query failed"),
                    ValueError("Antigravity CLI query failed"),
                ]
            ) as run:
                result = usage_float_module.fetch_antigravity_usage()

        self.assertTrue(result.available)
        self.assertTrue(result.stale)
        self.assertIsNone(result.error)
        self.assertEqual(
            [(window.id, window.used_pct) for window in result.windows],
            [(window.id, window.used_pct) for window in good.windows],
        )
        self.assertEqual(run.call_count, 3)
        sleep.assert_called_once_with(0)

    def test_repeated_usage_failure_without_cache_stays_a_failure(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            usage_float_module, "CACHE_PATH", Path(directory) / "cache.json"
        ), patch.object(
            usage_float_module, "ANTIGRAVITY_USAGE_RETRY_SECONDS", 0
        ), patch.object(
            usage_float_module, "find_antigravity_cli", return_value=Path("agy.exe")
        ), patch.object(
            usage_float_module, "_run_antigravity_cli", side_effect=[
                "1.3.2", ValueError("Antigravity CLI query failed"),
                ValueError("Antigravity CLI query failed"),
            ]
        ) as run, patch.object(usage_float_module.time, "sleep") as sleep:
            result = usage_float_module.fetch_antigravity_usage()

        self.assertFalse(result.available)
        self.assertEqual(result.error, "更新失败")
        self.assertFalse(result.stale)
        self.assertEqual(result.windows, [])
        self.assertEqual(run.call_count, 3)
        sleep.assert_called_once_with(0)
        rows = iter_display_rows([result], ["antigravity"])
        self.assertTrue(rows[0].failed)
        self.assertEqual(rows[0].summary, "更新失败")

    def test_missing_cli_does_not_retry(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            usage_float_module, "CACHE_PATH", Path(directory) / "cache.json"
        ), patch.object(
            usage_float_module, "find_antigravity_cli", return_value=None
        ), patch.object(usage_float_module, "_run_antigravity_cli") as run, patch.object(
            usage_float_module.time, "sleep"
        ) as sleep:
            usage_float_module.cache_put_provider(ProviderUsage(
                "antigravity", "agy",
                windows=usage_float_module._parse_antigravity_usage(self.report()),
                fetched_at=datetime.now(timezone.utc).isoformat(),
            ))
            result = usage_float_module.fetch_antigravity_usage()

        self.assertFalse(result.available)
        self.assertEqual(result.error, "更新失败")
        self.assertFalse(result.stale)
        run.assert_not_called()
        sleep.assert_not_called()

    def test_runner_caps_output(self) -> None:
        with patch.object(usage_float_module, "ANTIGRAVITY_MAX_OUTPUT", 64), self.assertRaises(ValueError):
            usage_float_module._run_antigravity_cli(Path(sys.executable), ["-c", "print('x' * 128)"], timeout=5)

    @unittest.skipUnless(os.name == "nt", "Windows process-tree cleanup")
    def test_runner_ends_the_query_at_its_time_limit(self) -> None:
        """Rule (_run_antigravity_cli): a query that reaches its time limit is ended with its job. It has no
        children to reap: the job refuses every start of another program."""
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        code = "import os,sys,time; from pathlib import Path; Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(60)"
        with TemporaryDirectory() as directory:
            pid_file = Path(directory) / "query.pid"
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    usage_float_module._run_antigravity_cli(Path(sys.executable), ["-c", code, str(pid_file)], timeout=2)
                self.assertTrue(pid_file.exists(), "The query was not launched")
            finally:
                if pid_file.exists():
                    handle = kernel.OpenProcess(0x100001, False, int(pid_file.read_text()))
                    if handle:
                        try:
                            stopped = kernel.WaitForSingleObject(handle, 2000) == 0
                            if not stopped:
                                kernel.TerminateProcess(handle, 1)
                                kernel.WaitForSingleObject(handle, 2000)
                            self.assertTrue(stopped, "The query outlived its time limit")
                        finally:
                            kernel.CloseHandle(handle)


class MeteredUsdUsageTests(unittest.TestCase):
    def test_key_info_origin_drops_a_trailing_v1(self) -> None:
        self.assertEqual(
            usage_float_module._metered_usd_origin("https://proxy.example.test/v1"),
            "https://proxy.example.test",
        )
        self.assertEqual(
            usage_float_module._metered_usd_origin("https://proxy.example.test"),
            "https://proxy.example.test",
        )

    def _override(self, directory: str, models: list[str]) -> None:
        override = Path(directory) / "accounts-override.json"
        override.write_text(json.dumps({"accounts": {"usd": {
            "billing": "metered", "label": "USD",
            "endpoint": "https://proxy.example.test/v1",
            "api_key": "sk-team-proxy",
            "budget_usd": 200,
            "models": models,
        }}}), encoding="utf-8")
        self._override_patch = patch.dict(
            usage_float_module.os.environ,
            {"AGENTCOMPASS_ACCOUNTS_OVERRIDE": str(override)},
            clear=False,
        )
        self._override_patch.start()
        self.addCleanup(self._override_patch.stop)

    def test_spent_first_text_keeps_cents(self) -> None:
        previous = usage_float_module._ACTIVE_LANGUAGE
        usage_float_module._ACTIVE_LANGUAGE = "zh"
        try:
            self.assertEqual(usage_float_module.format_metered_usd(2.65, 200), "已用 $2.65 / $200")
            self.assertEqual(usage_float_module.format_metered_usd(12.3, None), "已用 $12.30")
            self.assertEqual(usage_float_module.format_usd_amount(200), "$200")
            self.assertEqual(usage_float_module.format_usd_amount(2.5), "$2.50")
            self.assertNotIn("reset", usage_float_module.format_metered_usd(2.65, 200).lower())
            usage_float_module._ACTIVE_LANGUAGE = "en"
            self.assertEqual(usage_float_module.format_metered_usd(2.65, 200), "used $2.65 / $200")
        finally:
            usage_float_module._ACTIVE_LANGUAGE = previous

    def test_opencode_go_windows_show_remaining_dollars(self) -> None:
        previous = usage_float_module._ACTIVE_LANGUAGE
        usage_float_module._ACTIVE_LANGUAGE = "zh"
        try:
            provider = usage_float_module.ProviderUsage(
                "opencode-go", "OC Go", plan_label="Go", billing="subscription",
                windows=[
                    usage_float_module.UsageWindow("rolling", "5h", 25.0),
                    usage_float_module.UsageWindow("weekly", "7d", 10.0),
                    usage_float_module.UsageWindow("monthly", "30d", 0.0),
                ],
                usage_details={"limits_usd": {"rolling": 12.0, "weekly": 30.0, "monthly": 60.0}},
            )
            rows = usage_float_module._expand_display_rows([provider])
            by_window = {row.window_id: row for row in rows}
            self.assertEqual(by_window["rolling"].summary, "$9")
            self.assertEqual(by_window["weekly"].summary, "$27")
            self.assertEqual(by_window["monthly"].summary, "$60")
            self.assertTrue(all(row.title.startswith("oc go") for row in rows))
        finally:
            usage_float_module._ACTIVE_LANGUAGE = previous

    def test_opencode_go_windows_toggle_as_distinct_settings_blocks(self) -> None:
        provider = usage_float_module.ProviderUsage(
            "opencode-go", "OC Go", plan_label="Go", billing="subscription",
            windows=[
                usage_float_module.UsageWindow("rolling", "5h", 25.0),
                usage_float_module.UsageWindow("weekly", "7d", 10.0),
                usage_float_module.UsageWindow("monthly", "30d", 0.0),
            ],
            usage_details={"limits_usd": {"rolling": 12.0, "weekly": 30.0, "monthly": 60.0}},
        )
        only_week = usage_float_module.iter_display_rows([provider], ["opencode-go:7d"])
        self.assertEqual([row.window_id for row in only_week], ["weekly"])
        bare = usage_float_module.iter_display_rows([provider], ["opencode-go"])
        self.assertEqual([row.window_id for row in bare], ["rolling", "weekly", "monthly"])
        self.assertEqual(
            usage_float_module.provider_rows("opencode-go"),
            ("opencode-go:5h", "opencode-go:7d", "opencode-go:30d"),
        )

    def test_opencode_go_bare_saved_entry_expands_to_window_blocks(self) -> None:
        cfg = {
            "providers": ["opencode-go"],
            "provider_order": ["opencode-go"],
            "disabled_providers": [],
            "provider_columns": [["opencode-go"], []],
        }
        changed = usage_float_module.adopt_present_rows(
            cfg, list(usage_float_module.OPENCODE_GO_DISPLAY_ITEMS), whole_accounts=True)
        self.assertTrue(changed)
        self.assertEqual(cfg["providers"], list(usage_float_module.OPENCODE_GO_DISPLAY_ITEMS))
        flat = [pid for col in cfg["provider_columns"] for pid in col]
        self.assertEqual(sorted(flat), sorted(usage_float_module.OPENCODE_GO_DISPLAY_ITEMS))
        # A second adoption is a no-op once the blocks are saved.
        self.assertFalse(usage_float_module.adopt_present_rows(
            cfg, list(usage_float_module.OPENCODE_GO_DISPLAY_ITEMS), whole_accounts=True))

    def test_opencode_go_rows_survive_save_and_reload_with_one_off(self) -> None:
        self.assertEqual(
            usage_float_module.rows_of_no_kind(
                ["opencode-go", "opencode-go:5h", "opencode-go:7d", "opencode-go:30d", "opencode-go:9d"]),
            ["opencode-go:9d"],
        )
        cfg = {
            "providers": ["opencode-go:5h", "opencode-go:30d"],
            "provider_order": ["opencode-go:5h", "opencode-go:7d", "opencode-go:30d"],
            "disabled_providers": ["opencode-go:7d"],
            "provider_columns": [["opencode-go:5h", "opencode-go:7d", "opencode-go:30d"], []],
        }
        with TemporaryDirectory() as directory:
            target = Path(directory) / "config.json"
            with patch.object(usage_float_module, "CONFIG_PATH", target):
                usage_float_module.save_config(dict(cfg))
                loaded = usage_float_module.load_config()
        self.assertEqual([pid for pid in loaded["providers"] if "opencode" in pid],
                         ["opencode-go:5h", "opencode-go:30d"])
        self.assertEqual([pid for pid in loaded["disabled_providers"] if "opencode" in pid],
                         ["opencode-go:7d"])

    def test_opencode_go_without_limits_keeps_percent_display(self) -> None:
        provider = usage_float_module.ProviderUsage(
            "opencode-go", "OC Go", plan_label="Go", billing="subscription",
            windows=[usage_float_module.UsageWindow("rolling", "5h", 40.0)],
            usage_details={},
        )
        rows = usage_float_module._expand_display_rows([provider])
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0].summary)

    def test_opencode_go_credential_key_shares_the_collectors_digest(self) -> None:
        import hashlib
        home = usage_float_module.HOME / ".local" / "share" / "opencode"
        expected = hashlib.sha256((str(home.resolve()) + "\0" + "tok").encode()).hexdigest()
        with patch.object(usage_float_module, "_opencode_go_credential_material", return_value="tok"):
            self.assertEqual(usage_float_module.provider_credential_key("opencode-go"), expected)
        with patch.object(usage_float_module, "_opencode_go_credential_material", return_value=None):
            self.assertIsNone(usage_float_module.provider_credential_key("opencode-go"))

    def test_opencode_go_stale_shared_row_survives_a_forced_collect(self) -> None:
        import hashlib
        home = usage_float_module.HOME / ".local" / "share" / "opencode"
        key = hashlib.sha256((str(home.resolve()) + "\0" + "tok").encode()).hexdigest()
        row = {"provider_id": "opencode-go", "display_name": "OC Go", "plan_label": "Go",
               "available": True, "stale": False, "error": None, "summary": None,
               "credential_key": key, "billing": "subscription",
               "usage_details": {"limits_usd": {"rolling": 12.0}},
               "windows": [{"id": "rolling", "label": "5h", "used_pct": 25.0, "resets_at": None}],
               "fetched_at": "2026-12-11T00:00:00+00:00", "reset_block": None}
        with TemporaryDirectory() as directory:
            cache = Path(directory) / "usage-cache.json"
            cache.write_text(json.dumps({"providers": {"opencode-go": row}}), encoding="utf-8")
            with patch.object(usage_float_module, "CACHE_PATH", cache), \
                 patch.object(usage_float_module, "_opencode_go_credential_material", return_value="tok"):
                got = usage_float_module.collect_local_usage(["opencode-go"], force=True)
        self.assertEqual([p.provider_id for p in got], ["opencode-go"])
        self.assertTrue(got[0].windows)

    def test_opencode_go_availability_follows_the_shared_cache_row(self) -> None:
        with patch.object(usage_float_module, "cache_get_provider", return_value=None):
            self.assertFalse(usage_float_module.provider_available("opencode-go"))
            self.assertNotIn("opencode-go", usage_float_module.discovered_default_providers())
        with patch.object(usage_float_module, "cache_get_provider", return_value=object()):
            self.assertTrue(usage_float_module.provider_available("opencode-go"))
            discovered = usage_float_module.discovered_default_providers()
            self.assertIn("opencode-go:5h", discovered)
            self.assertIn("opencode-go:7d", discovered)
            self.assertIn("opencode-go:30d", discovered)
            self.assertNotIn("opencode-go", discovered)

    def test_old_settings_do_not_block_startup_and_save_clears_them(self) -> None:
        with TemporaryDirectory() as temp_dir:
            cfg = Path(temp_dir) / "config.json"
            raw = json.dumps({
                "language": "zh",
                "llm_proxy_api_key": "sk-test-key",
                "llm_proxy_timezone": "UTC+8",
                "llm_proxy_provider_id": "usd",
            })
            cfg.write_text(raw, encoding="utf-8")
            previous = usage_float_module._ACTIVE_LANGUAGE
            try:
                with patch.object(usage_float_module, "CONFIG_PATH", cfg):
                    loaded = usage_float_module.load_config()
                    self.assertEqual(cfg.read_text(encoding="utf-8"), raw)
                    self.assertEqual(loaded["language"], "zh")
                    self.assertNotIn("llm_proxy_api_key", loaded)
                    self.assertNotIn("llm_proxy_timezone", loaded)
                    self.assertIn("llm_proxy_api_key", usage_float_module._OBSOLETE_SETTINGS_KEYS)
                    self.assertIn("llm_proxy_timezone", usage_float_module._OBSOLETE_SETTINGS_KEYS)
                    self.assertEqual(usage_float_module._OBSOLETE_SETTINGS_PROVIDER, "usd")
                    usage_float_module._ACTIVE_LANGUAGE = "zh"
                    self.assertEqual(
                        usage_float_module._obsolete_settings_notice(),
                        "旧设置残留。在设置里保存一次即可清掉，或运行 agentcompass setup。",
                    )
                    usage_float_module._ACTIVE_LANGUAGE = "en"
                    self.assertEqual(
                        usage_float_module._obsolete_settings_notice(),
                        "Old settings remain. Save once in settings to clear them, or run agentcompass setup.",
                    )
                    loaded["language"] = "en"
                    usage_float_module.save_config(loaded)
                saved = json.loads(cfg.read_text(encoding="utf-8"))
                self.assertEqual(saved["language"], "en")
                self.assertNotIn("llm_proxy_api_key", saved)
                self.assertNotIn("llm_proxy_timezone", saved)
                self.assertNotIn("llm_proxy_provider_id", saved)
                self.assertNotIn("sk-test-key", cfg.read_text(encoding="utf-8"))
                self.assertEqual(usage_float_module._OBSOLETE_SETTINGS_KEYS, [])
                self.assertIsNone(usage_float_module._OBSOLETE_SETTINGS_PROVIDER)
            finally:
                usage_float_module._ACTIVE_LANGUAGE = previous

    def test_timezone_only_old_settings_show_on_the_status_line(self) -> None:
        with TemporaryDirectory() as temp_dir:
            cfg = Path(temp_dir) / "config.json"
            cfg.write_text(
                json.dumps({"language": "en", "llm_proxy_timezone": "UTC+8"}),
                encoding="utf-8",
            )
            previous = usage_float_module._ACTIVE_LANGUAGE
            try:
                with patch.object(usage_float_module, "CONFIG_PATH", cfg):
                    usage_float_module.load_config()
                    self.assertEqual(usage_float_module._OBSOLETE_SETTINGS_KEYS, ["llm_proxy_timezone"])
                    self.assertIsNone(usage_float_module._OBSOLETE_SETTINGS_PROVIDER)
                    self.assertEqual(
                        usage_float_module.float_status_line(),
                        "Old settings remain. Save once in settings to clear them, or run agentcompass setup.",
                    )
                    rows = usage_float_module._expand_display_rows([
                        usage_float_module.ProviderUsage("claude", "claude", available=False, error="更新失败"),
                    ])
                    self.assertTrue(rows)
                    notice = usage_float_module.float_status_line()
                    self.assertTrue(all(notice not in (row.detail or "") for row in rows))
                    self.assertTrue(all(notice not in (row.summary or "") for row in rows))
                    self.assertNotIn("", [row.provider_id for row in rows])
            finally:
                usage_float_module._ACTIVE_LANGUAGE = previous
                usage_float_module._OBSOLETE_SETTINGS_KEYS = []
                usage_float_module._OBSOLETE_SETTINGS_PROVIDER = None

    def test_account_override_is_the_only_source(self) -> None:
        with TemporaryDirectory() as temp_dir:
            override = Path(temp_dir) / "accounts-override.json"
            override.write_text(json.dumps({"accounts": {"usd": {
                "billing": "metered",
                "endpoint": "https://proxy.example.test/v1",
                "api_key": "sk-team-proxy",
                "budget_usd": 200,
                "models": ["declared-model"],
            }}}), encoding="utf-8")
            with patch.dict(
                usage_float_module.os.environ,
                {"AGENTCOMPASS_ACCOUNTS_OVERRIDE": str(override)},
                clear=False,
            ):
                self.assertTrue(usage_float_module.provider_available("usd"))
                self.assertFalse(usage_float_module.provider_available("api-proxy"))
                found = usage_float_module.discover_metered_usd_accounts()["usd"]
                self.assertEqual(found.origin, "https://proxy.example.test")
                self.assertFalse(hasattr(found, "openai_base"))
                self.assertFalse(hasattr(found, "models"))
                self.assertNotIn("sk-team-proxy", found.origin)

    def test_key_info_is_enough_and_a_balance_has_no_countdown(self) -> None:
        with TemporaryDirectory() as temp_dir:
            override = Path(temp_dir) / "accounts-override.json"
            override.write_text(json.dumps({"accounts": {"usd": {
                "billing": "metered", "label": "USD",
                "endpoint": "https://proxy.example.test/v1",
                "api_key": "sk-team-proxy",
                "budget_usd": 200,
                "models": ["declared-model"],
            }}}), encoding="utf-8")
            calls = []

            def fake(url, method="GET", headers=None, body=None, timeout=20):
                calls.append((method, url, (body or {}).get("model")))
                self.assertNotIn("sk-team-proxy", url)
                return 200, {"info": {"spend": 2.65, "max_budget": 50}}, {}

            with patch.dict(
                usage_float_module.os.environ,
                {"AGENTCOMPASS_ACCOUNTS_OVERRIDE": str(override)},
                clear=False,
            ), patch.object(usage_float_module, "http_json_response", side_effect=fake):
                row = usage_float_module.fetch_metered_usd_usage("usd")
        self.assertEqual(calls, [("GET", "https://proxy.example.test/key/info", None)])
        self.assertEqual(row.summary, "已用 $2.65 / $200")
        self.assertIsNone(row.windows[0].resets_at)
        self.assertAlmostEqual(row.windows[0].used_pct, 1.325)
        shown = iter_display_rows([row])
        self.assertEqual(shown[0].summary, "已用 $2.65 / $200")
        self.assertEqual(format_remaining(shown[0].resets_at), "")

    def test_permission_denial_shows_no_number_and_the_hover_says_why(self) -> None:
        previous = usage_float_module._ACTIVE_LANGUAGE
        try:
            with TemporaryDirectory() as temp_dir:
                self._override(temp_dir, ["declared-model"])
                calls = []

                def fake(url, method="GET", headers=None, body=None, timeout=20):
                    calls.append((method, url, body))
                    self.assertNotIn("sk-team-proxy", url)
                    return 403, {}, {}

                with patch.object(usage_float_module, "http_json_response", side_effect=fake):
                    row = usage_float_module.fetch_metered_usd_usage("usd")
            self.assertEqual([call[0] for call in calls], ["GET"])
            self.assertIsNone(calls[0][2])
            self.assertIsNone(row.summary)
            self.assertEqual(row.windows, [])
            self.assertFalse(row.available)
            self.assertIsNone(row.error)
            self.assertEqual(row.usage_details, {"kind": "metered_usd", "query": "no_permission"})
            usage_float_module._ACTIVE_LANGUAGE = "zh"
            shown = iter_display_rows([row])
            self.assertIsNone(shown[0].used_pct)
            self.assertIsNone(shown[0].summary)
            self.assertFalse(shown[0].failed)
            self.assertEqual(shown[0].detail, "无查询权限")
            blob = json.dumps(shown[0].__dict__, ensure_ascii=False)
            self.assertNotIn("$", blob)
            self.assertNotIn("已用", blob)
            self.assertNotIn("读不到", blob)
            usage_float_module._ACTIVE_LANGUAGE = "en"
            shown_en = iter_display_rows([row])
            self.assertEqual(shown_en[0].detail, "No permission to query usage")
            self.assertIsNone(shown_en[0].summary)
            self.assertFalse(shown_en[0].failed)
        finally:
            usage_float_module._ACTIVE_LANGUAGE = previous

    def test_other_misses_name_the_reason_and_are_not_permission(self) -> None:
        cases = (
            (500, {"error": "nope"}, "/key/info 返回 500"),
            (0, "timed out", "timed out"),
            (0, "", "网络错误"),
            (0, "reset sk-team-proxy Bearer secret", "读取失败"),
        )
        previous = usage_float_module._ACTIVE_LANGUAGE
        usage_float_module._ACTIVE_LANGUAGE = "zh"
        try:
            for status, payload, reason in cases:
                with self.subTest(status=status, reason=reason):
                    with TemporaryDirectory() as temp_dir:
                        self._override(temp_dir, [])
                        calls = []

                        def fake(url, method="GET", headers=None, body=None, timeout=20, status=status, payload=payload):
                            calls.append(method)
                            return status, payload, {}

                        with patch.object(usage_float_module, "http_json_response", side_effect=fake):
                            row = usage_float_module.fetch_metered_usd_usage("usd")
                    self.assertEqual(calls, ["GET"])
                    self.assertEqual(row.usage_details["query"], "failed")
                    self.assertEqual(row.usage_details["read_error"], reason)
                    shown = iter_display_rows([row])
                    self.assertTrue(shown[0].failed)
                    self.assertEqual(shown[0].detail, reason)
                    self.assertNotEqual(shown[0].detail, "无查询权限")
                    self.assertNotIn("sk-", shown[0].detail or "")
        finally:
            usage_float_module._ACTIVE_LANGUAGE = previous

    def test_display_reformats_spent_dollars_and_does_not_refill(self) -> None:
        previous = usage_float_module._ACTIVE_LANGUAGE
        usage_float_module._ACTIVE_LANGUAGE = "zh"
        try:
            item = ProviderUsage(
                provider_id="usd", display_name="USD", backend_kind="metered_usd",
                summary="used $12.34 / $200",
                windows=[UsageWindow("balance", "used", 6.17, "2026-01-01T00:00:00+00:00")],
                usage_details={"kind": "metered_usd", "spent_usd": 12.34, "budget_usd": 200},
                fetched_at="2026-01-01T00:00:00+00:00",
            )
            rows = iter_display_rows([item])
            self.assertEqual(rows[0].summary, "已用 $12.34 / $200")
            self.assertIsNone(rows[0].resets_at)
            self.assertAlmostEqual(rows[0].used_pct, 6.17)
            self.assertEqual(format_remaining(rows[0].resets_at), "")
            self.assertEqual(item.windows[0].resets_at, "2026-01-01T00:00:00+00:00")
        finally:
            usage_float_module._ACTIVE_LANGUAGE = previous


    def test_shortcut_config_migrates_legacy_double_ctrl_flag(self) -> None:
        disabled = usage_float_module._normalize_shortcut_config(
            {"double_ctrl_toggle": False}
        )
        self.assertFalse(disabled["shortcut_enabled"])
        enabled = usage_float_module._normalize_shortcut_config({})
        self.assertTrue(enabled["shortcut_enabled"])
        self.assertEqual(enabled["shortcut_mode"], "repeat")
        self.assertEqual(enabled["shortcut_key"], "ctrl")
        self.assertEqual(enabled["shortcut_repeat_count"], 2)

    def test_shortcut_combo_normalizes_and_keeps_modifiers_first(self) -> None:
        self.assertEqual(
            usage_float_module._normalize_shortcut_combo("w+ctrl+shift"),
            ["ctrl", "shift", "w"],
        )
        self.assertEqual(
            usage_float_module._normalize_shortcut_combo(["ctrl"]),
            ["ctrl", "alt"],
        )


class ProviderConfigTests(unittest.TestCase):
    def test_new_present_rows_are_enabled_unless_already_disabled(self) -> None:
        present = ["codex-2:7d", "codex-2:5h", *usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS]
        order, enabled, disabled = usage_float_module.resolve_provider_config(
            ["claude", "codex", "grok"],
            ["antigravity:3p-5h"],
            ["claude", "codex", "grok"],
            present=present,
        )
        self.assertEqual(order, ["claude:fable", "claude:7d", "claude:5h", "codex:7d", "codex:5h", "codex-2:7d", "codex-2:5h", "grok", *usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS])
        self.assertEqual(enabled, [pid for pid in order if pid != "antigravity:3p-5h"])
        self.assertEqual(disabled, ["antigravity:3p-5h"])

    def test_disabled_providers_keep_order_and_stay_hidden(self) -> None:
        order, enabled, disabled = usage_float_module.resolve_provider_config(
            ["grok", "codex"],
            ["claude"],
            ["grok", "codex", "claude"],
        )
        self.assertEqual(order, ["grok", "codex:7d", "codex:5h", "claude:fable", "claude:7d", "claude:5h"])
        self.assertEqual(enabled, ["grok", "codex:7d", "codex:5h"])
        self.assertEqual(disabled, ["claude:fable", "claude:7d", "claude:5h"])

    def test_unchecking_every_row_stays_empty(self) -> None:
        order, enabled, disabled = usage_float_module.resolve_provider_config(
            [],
            list(DEFAULT_PROVIDERS),
            list(DEFAULT_PROVIDERS),
        )
        self.assertEqual(order, list(DEFAULT_PROVIDERS))
        self.assertEqual(enabled, [])
        self.assertEqual(disabled, list(DEFAULT_PROVIDERS))

    def test_move_provider_places_source_on_target_index(self) -> None:
        self.assertEqual(
            usage_float_module.move_provider(
                ["codex:5h", "grok", "claude:5h"], "codex:5h", "claude:5h"
            ),
            ["grok", "claude:5h", "codex:5h"],
        )
        self.assertEqual(
            usage_float_module.move_provider(
                ["codex:5h", "grok", "claude:5h"], "claude:5h", "codex:5h"
            ),
            ["claude:5h", "codex:5h", "grok"],
        )

    def test_load_config_preserves_explicit_disabled_list(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                json.dumps(
                    {
                        "providers": ["grok", "codex"],
                        "provider_order": ["grok", "codex", "claude"],
                        "disabled_providers": ["claude"],
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(usage_float_module, "CONFIG_PATH", config_path):
                config = usage_float_module.load_config()

        self.assertEqual(
            config["provider_order"],
            ["grok", "codex:7d", "codex:5h", "claude:fable", "claude:7d", "claude:5h"],
        )
        self.assertEqual(config["providers"], ["grok", "codex:7d", "codex:5h"])
        self.assertEqual(config["disabled_providers"], ["claude:fable", "claude:7d", "claude:5h"])

    def test_scan_providers_reports_login_state_in_saved_order(self) -> None:
        availability = {
            "codex": True,
            "codex-2": False,
            "grok": True,
            "claude": False,
        }
        with patch.object(
            usage_float_module,
            "provider_available",
            side_effect=lambda pid: availability.get(
                usage_float_module.provider_fetch_id(pid), False
            ),
        ), patch.object(
            usage_float_module,
            "discovered_default_providers",
            return_value=list(DEFAULT_PROVIDERS),
        ):
            rows = usage_float_module.scan_providers(
                ["grok", "codex"],
                ["grok", "codex", "claude"],
            )

        # Saved rows in their order, then the rows discovery names.
        self.assertEqual(
            [row["id"] for row in rows],
            ["grok", "codex:7d", "codex:5h", "claude:fable", "claude:7d", "claude:5h", "codex-2:7d", "codex-2:5h", *usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS, *usage_float_module.OPENCODE_GO_DISPLAY_ITEMS],
        )
        self.assertEqual(rows[0]["label"], "Grok")
        self.assertEqual(rows[1]["label"], "Codex 7d")
        self.assertEqual(rows[3]["label"], "fable 7d")
        self.assertTrue(rows[0]["available"])
        self.assertTrue(rows[1]["available"])
        self.assertFalse(rows[3]["available"])
        self.assertFalse(rows[6]["available"])

    def test_discover_metered_usd_from_accounts_override_and_pi_usage(self) -> None:
        with TemporaryDirectory() as temp_dir:
            override = Path(temp_dir) / "accounts-override.json"
            override.write_text(
                json.dumps(
                    {
                        "accounts": {
                            "team-proxy": {
                                "billing": "metered",
                                "endpoint": "https://proxy.example.test",
                                "api_key": "sk-team-proxy",
                                "label": "Team Proxy",
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            pi_home = Path(temp_dir) / "pi-agent"
            pi_home.mkdir()
            (pi_home / "auth.json").write_text(
                json.dumps(
                    {
                        "openai-codex": {
                            "type": "oauth",
                            "access": "pi-access-tok",
                            "refresh": "pi-refresh-tok",
                            "accountId": "distinct-pi-account",
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(
                usage_float_module.os.environ,
                {
                    "AGENTCOMPASS_ACCOUNTS_OVERRIDE": str(override),
                    "PI_CODING_AGENT_DIR": str(pi_home),
                },
                clear=False,
            ), patch.object(usage_float_module, "HOME", Path(temp_dir)), patch.object(
                usage_float_module, "CONFIG_PATH", Path(temp_dir) / "config.json"
            ):
                proxies = usage_float_module.discover_metered_usd_accounts()
                self.assertIn("team-proxy", proxies)
                self.assertEqual(
                    proxies["team-proxy"].origin,
                    "https://proxy.example.test",
                )
                self.assertFalse(hasattr(proxies["team-proxy"], "openai_base"))
                self.assertFalse(hasattr(proxies["team-proxy"], "models"))
                self.assertTrue(usage_float_module.provider_available("team-proxy"))
                self.assertTrue(usage_float_module.provider_available("pi"))
                discovered = usage_float_module.discovered_default_providers()
                self.assertIn("team-proxy", discovered)
                self.assertIn("pi", discovered)



class ClaudeResetTests(unittest.TestCase):
    # Shape captured live from /api/oauth/usage?cedar_ember=1&skip_spend=1.
    LIVE_GRANT = {
        "id": "opus55-launch-promax-20260921",
        "label": "Claude Opus 5.5 launch: one usage-limit reset for Pro and Max",
        "resets_total": 1,
        "resets_left": 1,
        "starts_at": "2026-09-22T16:00:00+00:00",
        "ends_at": "2026-10-22T16:00:00+00:00",
        "clears": ["five_hour", "seven_day", "seven_day_overage_included"],
        "paused": False,
        "usable_now": True,
        "use_requires_limit": False,
        "blocking": [],
    }

    def block(self, **overrides):
        payload = {
            "eligible": True,
            "ineligible_reason": None,
            "at_limit": False,
            "exhausted": [],
            "grants": [dict(self.LIVE_GRANT)],
            "next_grant_id": self.LIVE_GRANT["id"],
            "weekly_resets_at": "2026-09-24T21:00:00+00:00",
            "cooldown_until": None,
        }
        payload.update(overrides)
        return payload

    def test_live_grant_shape_is_read_into_the_fields_the_hud_shows(self) -> None:
        status = parse_claude_reset_status(self.block())

        self.assertTrue(status.available)
        self.assertEqual(status.resets_left, 1)
        self.assertTrue(status.usable_now)
        self.assertFalse(status.use_requires_limit)
        self.assertEqual(status.expires_at, "2026-10-22T16:00:00+00:00")
        self.assertEqual(status.weekly_resets_at, "2026-09-24T21:00:00+00:00")
        self.assertIn("Opus 5.5", status.label or "")
        self.assertEqual(
            status.clears, ("five_hour", "seven_day", "seven_day_overage_included")
        )

    def test_an_ineligible_account_reports_its_reason_and_no_resets(self) -> None:
        status = parse_claude_reset_status(
            {
                "eligible": False,
                "ineligible_reason": "surface",
                "at_limit": False,
                "grants": [],
                "next_grant_id": None,
                "weekly_resets_at": None,
                "cooldown_until": None,
            }
        )

        self.assertFalse(status.available)
        self.assertEqual(status.resets_left, 0)
        self.assertEqual(status.ineligible_reason, "surface")

    def test_spent_and_paused_grants_do_not_count_as_available(self) -> None:
        spent = dict(self.LIVE_GRANT, resets_left=0)
        paused = dict(self.LIVE_GRANT, id="paused", paused=True)

        status = parse_claude_reset_status(self.block(grants=[spent, paused]))

        self.assertFalse(status.available)
        self.assertEqual(status.resets_left, 0)

    def test_the_grant_that_lapses_first_supplies_the_headline(self) -> None:
        late = dict(
            self.LIVE_GRANT,
            id="late",
            label="late one",
            ends_at="2026-12-01T00:00:00+00:00",
            clears=["seven_day"],
        )
        soon = dict(
            self.LIVE_GRANT,
            id="soon",
            label="soon one",
            resets_left=2,
            ends_at="2026-10-01T00:00:00+00:00",
            clears=["five_hour"],
        )

        status = parse_claude_reset_status(self.block(grants=[late, soon]))

        self.assertEqual(status.resets_left, 3)
        self.assertEqual(status.label, "soon one")
        self.assertEqual(status.expires_at, "2026-10-01T00:00:00+00:00")
        self.assertEqual(status.clears, ("five_hour",))

    def test_camel_case_and_epoch_grants_are_accepted(self) -> None:
        grant = {
            "grantId": "camel",
            "resetsLeft": 2,
            "endsAt": 1792000000,
            "usableNow": True,
            "useRequiresLimit": True,
            "limitTypes": ["five_hour"],
        }

        status = parse_claude_reset_status({"grants": [grant]})

        self.assertEqual(status.resets_left, 2)
        self.assertTrue(status.usable_now)
        self.assertTrue(status.use_requires_limit)
        self.assertEqual(status.clears, ("five_hour",))
        self.assertIsNotNone(status.expires_at)

    def test_a_missing_block_degrades_to_nothing_available(self) -> None:
        for value in (None, {}, [], "nope"):
            status = parse_claude_reset_status(value)
            self.assertFalse(status.available)
            self.assertEqual(status.resets_left, 0)

    def claude_provider(self, block) -> ProviderUsage:
        return ProviderUsage(
            provider_id="claude",
            display_name="claude",
            windows=[
                UsageWindow(id="weekly_fable", label="fable 7d", used_pct=66.0),
                UsageWindow(id="five_hour", label="5h", used_pct=16.0),
            ],
            reset_block=block,
        )

    def test_settings_items_order_and_filter_claude_rows(self) -> None:
        provider = self.claude_provider(self.block())
        provider.windows.insert(
            1, UsageWindow(id="seven_day", label="7d", used_pct=40.0)
        )
        codex = ProviderUsage(
            provider_id="codex",
            display_name="codex",
            windows=[UsageWindow(id="w", label="5h", used_pct=1.0)],
        )

        rows = iter_display_rows(
            [provider, codex], ["claude:5h", "codex", "claude:fable"]
        )

        self.assertEqual(
            [row.title for row in rows], ["claude 5h", "codex", "fable 7d"]
        )
        # Every row still shows when no Settings order is given.
        self.assertEqual(len(iter_display_rows([provider, codex])), 4)

    def test_a_failed_claude_line_takes_its_first_rows_place(self) -> None:
        failed = ProviderUsage(
            provider_id="claude", display_name="claude", available=False, error="更新失败"
        )
        codex = ProviderUsage(
            provider_id="codex",
            display_name="codex",
            windows=[UsageWindow(id="w", label="5h", used_pct=1.0)],
        )

        rows = iter_display_rows([codex, failed], ["claude:5h", "codex"])
        self.assertEqual([row.title for row in rows], ["claude", "codex"])
        self.assertEqual(iter_display_rows([codex, failed], ["codex"])[0].title, "codex")
        self.assertEqual(len(iter_display_rows([codex, failed], ["codex"])), 1)

    def test_claude_items_fetch_claude_once(self) -> None:
        calls = []
        with patch.object(
            usage_float_module,
            "fetch_claude_usage",
            side_effect=lambda **_kw: calls.append(1) or ProviderUsage(provider_id="claude"),
        ):
            out = usage_float_module.collect_local_usage(["claude:fable", "claude:5h"])

        self.assertEqual(len(calls), 1)
        self.assertEqual([p.provider_id for p in out], ["claude"])

    def test_claude_7d_and_5h_rows_open_their_own_reset_dialogs(self) -> None:
        provider = self.claude_provider(self.block())
        provider.windows.insert(1, UsageWindow(id="seven_day", label="7d", used_pct=40.0))
        rows = iter_display_rows([provider])
        targets = {
            row.window_id: usage_float_module.reset_target_id(row)
            for row in rows
            if row_opens_reset_ui(row)
        }

        # fable 7d is a model-scoped window that no reset refills.
        self.assertEqual(targets, {"seven_day": "claude:7d", "five_hour": "claude:5h"})

    # Shape captured live from the same usage response (account not enrolled).
    LIVE_SESSION_BLOCK = {
        "eligible": False,
        "ineligible_reason": "not_at_wall",
        "in_experiment": False,
        "arm": None,
        "available": False,
        "next_available_at": None,
        "weekly_resets_at": None,
        "resets_per_week": 1,
        "event_props": None,
    }

    def test_an_unenrolled_session_reset_is_not_offered(self) -> None:
        reset = usage_float_module.parse_claude_session_reset(self.LIVE_SESSION_BLOCK)

        self.assertFalse(reset.offered)
        self.assertFalse(reset.claimable)
        self.assertEqual(reset.ineligible_reason, "not_at_wall")

    def test_a_session_reset_is_claimable_only_when_available_in_the_reset_arm(self) -> None:
        live = dict(self.LIVE_SESSION_BLOCK, eligible=True, ineligible_reason=None,
                    in_experiment=True, arm="reset", available=True)
        self.assertTrue(usage_float_module.parse_claude_session_reset(live).claimable)
        for change in ({"arm": "control"}, {"available": False}, {"eligible": False}):
            reset = usage_float_module.parse_claude_session_reset(dict(live, **change))
            self.assertFalse(reset.claimable, change)

    def test_a_rate_limited_read_shows_the_last_cached_numbers(self) -> None:
        with TemporaryDirectory() as temp_dir, patch.object(
            usage_float_module, "CACHE_PATH", Path(temp_dir) / "cache.json"
        ), patch.object(
            usage_float_module, "read_claude_oauth", return_value=({"accessToken": "t"}, None)
        ), patch.object(
            usage_float_module, "claude_authorized_json", return_value=(429, None)
        ):
            self.assertFalse(usage_float_module.fetch_claude_usage(force=True).available)

            good = self.claude_provider(self.block())
            good.available = True
            good.fetched_at = datetime.now(timezone.utc).isoformat()
            usage_float_module.cache_put_provider(good)
            shown = usage_float_module.fetch_claude_usage(force=True)
            # Backoff is now set, so the unforced refresh uses the cache too.
            backed_off = usage_float_module.fetch_claude_usage()

        for result in (shown, backed_off):
            self.assertTrue(result.available)
            self.assertTrue(result.stale)
            self.assertEqual([w.id for w in result.windows], ["weekly_fable", "five_hour"])

    def test_session_reset_is_read_from_the_at_wall_usage_query(self) -> None:
        # The regular usage read returns juniper_tide as null.
        calls = []

        def fake(url, **kwargs):
            calls.append(url)
            return 200, {"juniper_tide": self.LIVE_SESSION_BLOCK}

        with patch.object(usage_float_module, "claude_authorized_json", side_effect=fake):
            reset, error = usage_float_module.fetch_claude_session_reset()

        self.assertIsNone(error)
        self.assertEqual(reset.ineligible_reason, "not_at_wall")
        self.assertIn("at_wall=1", calls[0])

    def test_session_claim_posts_only_the_program(self) -> None:
        calls = []

        def fake(url, **kwargs):
            calls.append((url, kwargs))
            return 200, {"result": "already_used"}

        # Mocked: a real claim would spend this week's reset.
        with patch.object(
            usage_float_module, "claude_organization_uuid", return_value="org-1"
        ), patch.object(usage_float_module, "claude_authorized_json", side_effect=fake):
            result = usage_float_module.claim_claude_session_reset()

        self.assertFalse(result.ok)
        self.assertIn("已经用过", result.message)
        url, kwargs = calls[0]
        self.assertTrue(url.endswith("/api/organizations/org-1/reset_rate_limits"))
        self.assertEqual(kwargs["body"], {"program": "juniper_tide"})

    def test_reset_block_survives_the_usage_cache_round_trip(self) -> None:
        block = self.block()
        restored = usage_float_module._provider_from_dict(
            usage_float_module._provider_to_dict(self.claude_provider(block))
        )

        self.assertEqual(restored.reset_block, block)
        self.assertEqual(claude_reset_status(restored).resets_left, 1)

    def test_weekly_scoped_claude_windows_declare_provider_models(self) -> None:
        payload = {
            "limits": [
                {
                    "kind": "weekly_scoped",
                    "scope": {"model": {"display_name": "Fable"}},
                    "percent": 66.0,
                    "resets_at": "2026-11-08T00:00:00Z",
                },
            ],
            "five_hour": {"utilization": 16.0, "resets_at": "2026-11-04T06:00:00Z"},
        }
        with TemporaryDirectory() as temp_dir, patch.object(
            usage_float_module, "CACHE_PATH", Path(temp_dir) / "cache.json"
        ), patch.object(
            usage_float_module, "read_claude_oauth", return_value=({"accessToken": "t"}, None)
        ), patch.object(
            usage_float_module, "claude_authorized_json", return_value=(200, payload)
        ):
            result = usage_float_module.fetch_claude_usage(force=True, provider_id="claude")
        self.assertTrue(result.available)
        self.assertEqual([w.id for w in result.windows], ["weekly_fable", "five_hour"])
        self.assertEqual([w.models for w in result.windows], [["Fable"], None])
        serialized = usage_float_module._provider_to_dict(result)
        self.assertEqual(serialized["windows"][0].get("models"), ["Fable"])
        self.assertNotIn("models", serialized["windows"][1])
        restored = usage_float_module._provider_from_dict(serialized)
        self.assertEqual([w.models for w in restored.windows], [["Fable"], None])

    def test_the_usage_request_identifies_as_the_installed_cli(self) -> None:
        # Without this the server answers ineligible_reason="surface".
        headers = usage_float_module.claude_request_headers("token")
        version = usage_float_module.claude_cli_version()

        self.assertEqual(headers["anthropic-client-platform"], "cli")
        self.assertEqual(headers["anthropic-client-version"], version)
        self.assertTrue(headers["User-Agent"].startswith(f"claude-cli/{version}"))
        self.assertIn("cedar_ember=1", usage_float_module.CLAUDE_USAGE_RESET_URL)

    def test_only_the_next_usable_grant_is_claimable(self) -> None:
        queued = dict(self.LIVE_GRANT, id="queued", ends_at="2026-12-01T00:00:00+00:00")
        status = parse_claude_reset_status(
            self.block(grants=[queued, dict(self.LIVE_GRANT)])
        )

        self.assertEqual(
            [g.grant_id for g in status.grants], [self.LIVE_GRANT["id"], "queued"]
        )
        self.assertTrue(status.claimable(status.grants[0]))
        self.assertFalse(status.claimable(status.grants[1]))

        waiting = parse_claude_reset_status(
            self.block(grants=[dict(self.LIVE_GRANT, usable_now=False)])
        )
        self.assertFalse(waiting.claimable(waiting.grants[0]))

    # No test below reaches the network: a real claim would spend the reset.
    def claim(self, response, *, grant_id=None, request_id="req-1"):
        calls = []

        def fake(url, **kwargs):
            calls.append((url, kwargs))
            return response

        with patch.object(
            usage_float_module, "claude_organization_uuid", return_value="org-1"
        ), patch.object(usage_float_module, "claude_authorized_json", side_effect=fake):
            result = usage_float_module.claim_claude_reset(
                grant_id or self.LIVE_GRANT["id"], request_id=request_id
            )
        return result, calls

    def test_claim_posts_the_cli_payload_to_the_org_endpoint(self) -> None:
        result, calls = self.claim(
            (200, {"result": "reset", "resets_left": 0, "cleared": ["five_hour"]})
        )

        self.assertTrue(result.ok)
        self.assertTrue(result.settled)
        self.assertIn("5 小时会话", result.message)
        url, kwargs = calls[0]
        self.assertEqual(
            url, "https://api.anthropic.com/api/organizations/org-1/reset_rate_limits"
        )
        self.assertEqual(kwargs["method"], "POST")
        self.assertEqual(
            kwargs["body"],
            {
                "program": "cedar_ember",
                "grant_id": self.LIVE_GRANT["id"],
                "request_id": "req-1",
            },
        )

    def test_a_refused_claim_is_settled_and_not_reported_as_success(self) -> None:
        result, _calls = self.claim((200, {"result": "not_limited"}))

        self.assertFalse(result.ok)
        self.assertTrue(result.settled)
        self.assertIn("未消耗", result.message)

    def test_an_unanswered_claim_stays_unsettled_so_its_id_is_reused(self) -> None:
        for response in ((0, "timed out"), (502, None), (429, None)):
            result, _calls = self.claim(response)
            self.assertFalse(result.ok)
            self.assertFalse(result.settled)

    def test_malformed_ids_are_never_sent(self) -> None:
        for grant_id, request_id in (("Bad Id", "req"), ("ok", "has space"), ("ok", "")):
            result, calls = self.claim(
                (200, {"result": "reset"}), grant_id=grant_id, request_id=request_id
            )
            self.assertFalse(result.ok)
            self.assertEqual(calls, [])


class UnifiedInterfaceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.temp_dir = Path(temporary.name)
        for patcher in (
            patch.object(usage_float_module, 'CACHE_PATH', self.temp_dir / 'cache.json'),
            patch.object(usage_float_module, 'provider_credential_key', return_value='local-slot'),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_fetch_all_collects_local_usage_directly(self):
        row = ProviderUsage(provider_id='claude-2', display_name='claude-2',
                            credential_key='local-slot', windows=[UsageWindow('five_hour', '5h', 12)],
                            stale=True, fetched_at='2026-10-15T00:00:00Z')
        with patch.object(usage_float_module, 'collect_local_usage', return_value=[row]) as direct, patch.object(
            usage_float_module, 'refresh_local_activity'
        ) as activity:
            result = usage_float_module.fetch_all(['claude-2:5h', 'claude-2:7d'])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].windows[0].used_pct, 12)
        self.assertTrue(result[0].stale)
        activity.assert_called_once()
        direct.assert_called_once_with(['claude-2:5h', 'claude-2:7d'], force=False)

    def test_manual_refresh_passes_force_to_collect_local_usage(self):
        row = ProviderUsage(provider_id='claude', display_name='claude',
                            credential_key='local-slot', windows=[UsageWindow('five_hour', '5h', 34)],
                            fetched_at=datetime.now(timezone.utc).isoformat())
        with patch.object(usage_float_module, 'collect_local_usage', return_value=[row]) as direct, patch.object(
            usage_float_module, 'refresh_local_activity'
        ) as activity:
            result = usage_float_module.fetch_all(['claude:5h'], force=True)
        self.assertEqual(result[0].windows[0].used_pct, 34)
        activity.assert_called_once()
        direct.assert_called_once_with(['claude:5h'], force=True)

    def test_dynamic_discovery_supports_custom_provider_names_and_identifies_backend(self):
        magpie_home = self.temp_dir / '.claude-magpie'
        magpie_home.mkdir()
        (magpie_home / 'settings.json').write_text(json.dumps({
            'env': {
                'ANTHROPIC_BASE_URL': 'https://gateway.example.com/api/anthropic',
                'ANTHROPIC_AUTH_TOKEN': 'magpie-secret-token',
            }
        }), encoding='utf-8')
        api_home = self.temp_dir / '.claude-api'
        api_home.mkdir()
        (api_home / 'settings.json').write_text(json.dumps({
            'env': {
                'ANTHROPIC_BASE_URL': 'https://api.anthropic.com',
                'ANTHROPIC_API_KEY': 'sk-ant-api03-test',
            }
        }), encoding='utf-8')
        paseo_cfg = {
            'claude-magpie': {'extends': 'claude', 'env': {'CLAUDE_CONFIG_DIR': str(magpie_home)}},
            'claude-api': {'extends': 'claude', 'env': {'CLAUDE_CONFIG_DIR': str(api_home)}},
        }
        with patch.object(usage_float_module, 'HOME', self.temp_dir), patch.object(
            usage_float_module, 'CLAUDE_HOME', self.temp_dir / '.claude'
        ), patch.object(
            usage_float_module, 'CLAUDE_HOME_2', self.temp_dir / '.claude-2'
        ), patch.object(
            usage_float_module, '_read_paseo_providers', return_value=paseo_cfg
        ):
            homes = usage_float_module.discover_claude_homes()
            self.assertIn('claude-magpie', homes)
            self.assertIn('claude-api', homes)
            self.assertNotIn('claude-2', homes)
            magpie_info = usage_float_module.claude_backend_info('claude-magpie')
            self.assertEqual(magpie_info['backend_kind'], 'gateway')
            self.assertEqual(magpie_info['billing'], 'subscription')
            api_info = usage_float_module.claude_backend_info('claude-api')
            self.assertEqual(api_info['backend_kind'], 'api')
            self.assertEqual(api_info['billing'], 'metered')

    def test_non_magpie_third_party_gateway_falls_back_after_probe_and_activity_writes_default(self) -> None:
        third_party = self.temp_dir / '.claude-openrouter'
        third_party.mkdir()
        (third_party / 'settings.json').write_text(json.dumps({
            'env': {
                'ANTHROPIC_BASE_URL': 'https://openrouter.example.com/api',
                'ANTHROPIC_AUTH_TOKEN': 'or-token',
            }
        }), encoding='utf-8')
        default_cache = self.temp_dir / '.usage-float' / 'usage-cache.json'
        with patch.object(usage_float_module, 'HOME', self.temp_dir), patch.object(
            usage_float_module, 'CACHE_PATH', default_cache
        ), patch.object(
            usage_float_module, '_read_paseo_providers', return_value={}
        ), patch.object(
            usage_float_module, 'http_json', return_value=(404, {'error': 'not found'})
        ):
            res = usage_float_module.fetch_claude_usage(provider_id='claude-openrouter')
            self.assertFalse(res.available)
            info = usage_float_module.claude_backend_info('claude-openrouter')
            self.assertEqual(info['backend_kind'], 'gateway')
            self.assertEqual(info['billing'], 'metered')
            usage_float_module.refresh_local_activity()
            self.assertTrue((self.temp_dir / '.agent-compass' / 'usage-activity.json').is_file())


class ProviderColumnTests(unittest.TestCase):
    def test_resolve_provider_columns_splits_enabled_items_into_two_columns(self) -> None:
        all_ids = list(DEFAULT_PROVIDERS)
        enabled = all_ids[:4]
        disabled = all_ids[4:]
        left, right = usage_float_module.resolve_provider_columns(
            enabled, disabled, all_ids, None
        )
        self.assertEqual(left[:2], enabled[:2])
        self.assertEqual(right[:2], enabled[2:4])
        self.assertEqual(set(left + right), set(all_ids))

    def test_resolve_provider_columns_respects_saved_two_column_assignment(self) -> None:
        all_ids = list(DEFAULT_PROVIDERS)
        enabled = ["claude:7d", "codex:5h", "grok"]
        disabled = [pid for pid in all_ids if pid not in set(enabled)]
        saved_cols = [["codex:5h"], ["claude:7d", "grok", *disabled]]
        left, right = usage_float_module.resolve_provider_columns(
            enabled, disabled, all_ids, saved_cols
        )
        self.assertEqual(left, ["codex:5h"])
        self.assertEqual(right[:2], ["claude:7d", "grok"])
        self.assertEqual(set(left + right), set(all_ids))

    def test_move_provider_in_columns_moves_across_and_within_columns(self) -> None:
        left = ["claude:7d", "claude:5h"]
        right = ["codex:5h", "api-proxy"]
        new_left, new_right = usage_float_module.move_provider_in_columns(
            left, right, "codex:5h", 0, 1
        )
        self.assertEqual(new_left, ["claude:7d", "codex:5h", "claude:5h"])
        self.assertEqual(new_right, ["api-proxy"])

        reordered_left, reordered_right = usage_float_module.move_provider_in_columns(
            new_left, new_right, "claude:5h", 1, 0
        )
        self.assertEqual(reordered_left, ["claude:7d", "codex:5h"])
        self.assertEqual(reordered_right, ["claude:5h", "api-proxy"])


class WallpaperDirectoryAndIndexTests(unittest.TestCase):
    def test_middle_elide_path_preserves_first_and_last_segments(self) -> None:
        short = r"E:\Wallpapers\Anime"
        self.assertEqual(usage_float_module._middle_elide_path(short, 38), short)

        long_path = r"E:\MediaLibrary\DynamicWallpapers\2026_Collection\Season_Autumn\4K_Vertical\SubFolder_Final"
        elided = usage_float_module._middle_elide_path(long_path, 38)
        self.assertTrue(elided.startswith(r"E:\MediaLibrary"))
        self.assertTrue(elided.endswith("SubFolder_Final"))
        self.assertIn("…", elided)

        rel_label = "DynamicWallpapers / 2026_Collection / Season_Autumn / 4K_Vertical / SubFolder_Final"
        elided_rel = usage_float_module._middle_elide_path(rel_label, 38)
        self.assertTrue(elided_rel.startswith("DynamicWallpapers"))
        self.assertTrue(elided_rel.endswith("SubFolder_Final"))
        self.assertIn("…", elided_rel)

    def test_wallpaper_bucket_directory_respects_recursion_depth_per_root(self) -> None:
        root_a = Path(r"E:\Wallpapers\PackA")
        deep_file = root_a / "Cat1" / "Sub2" / "Sub3" / "clip.mp4"
        direct_file = root_a / "root_clip.mp4"

        # Depth 0: everything under root_a is grouped into root_a itself
        self.assertEqual(
            usage_float_module._wallpaper_bucket_directory(
                deep_file, [str(root_a)], {str(root_a): 0}
            ),
            root_a,
        )
        # Depth 1 (default): grouped into first-level subdirectory Cat1
        self.assertEqual(
            usage_float_module._wallpaper_bucket_directory(
                deep_file, [str(root_a)], {str(root_a): 1}
            ),
            root_a / "Cat1",
        )
        # Depth 2: grouped into second-level subdirectory Cat1/Sub2
        self.assertEqual(
            usage_float_module._wallpaper_bucket_directory(
                deep_file, [str(root_a)], {str(root_a): 2}
            ),
            root_a / "Cat1" / "Sub2",
        )
        # Direct file in root_a stays in root_a at any depth
        self.assertEqual(
            usage_float_module._wallpaper_bucket_directory(
                direct_file, [str(root_a)], {str(root_a): 2}
            ),
            root_a,
        )

    def test_media_directories_and_weighted_random_use_configured_depths(self) -> None:
        root_a = Path(r"E:\Wallpapers\PackA")
        files = [
            root_a / "A1" / "Deep1" / "v1.mp4",
            root_a / "A1" / "Deep2" / "v2.mp4",
            root_a / "A2" / "Deep3" / "v3.mp4",
        ]
        dirs_depth_1 = usage_float_module._wallpaper_media_directories(
            files, [str(root_a)], {str(root_a): 1}
        )
        self.assertEqual(
            [d for d, _count in dirs_depth_1],
            [root_a / "A1", root_a / "A2"],
        )
        self.assertEqual([count for _d, count in dirs_depth_1], [2, 1])

        dirs_depth_2 = usage_float_module._wallpaper_media_directories(
            files, [str(root_a)], {str(root_a): 2}
        )
        self.assertEqual(
            [d for d, _count in dirs_depth_2],
            [
                root_a / "A1" / "Deep1",
                root_a / "A1" / "Deep2",
                root_a / "A2" / "Deep3",
            ],
        )

        # Weighting A2=100 and A1=0 at depth 1 only picks files under A2
        chosen, _offset = usage_float_module._randomize_wallpaper_session(
            files,
            folder_weights={str(root_a / "A1"): 0, str(root_a / "A2"): 100},
            random_mode=usage_float_module.WALLPAPER_RANDOM_MODE_DIRECTORY,
            root_folders=[str(root_a)],
            folder_depths={str(root_a): 1},
        )
        self.assertEqual(chosen, [root_a / "A2" / "Deep3" / "v3.mp4"])

    def test_wallpaper_index_cache_roundtrip_and_lookup(self) -> None:
        with TemporaryDirectory() as temp_dir:
            cache_file = Path(temp_dir) / "wallpaper-index.json"
            folder_a = str(Path(temp_dir) / "FolderA")
            file_1 = str(Path(folder_a) / "sub" / "a.mp4")
            file_2 = str(Path(folder_a) / "sub" / "b.png")
            raw_cache = {
                folder_a: {
                    "files": [file_1, file_2],
                    "updated_at": 1700000000.0,
                }
            }
            usage_float_module.save_wallpaper_index_cache(raw_cache, cache_file)
            loaded = usage_float_module.load_wallpaper_index_cache(cache_file)
            media, unindexed = usage_float_module._cached_wallpaper_media_for_folders(
                [folder_a, str(Path(temp_dir) / "UnindexedFolder")],
                loaded,
            )
            self.assertEqual(media, [Path(file_1), Path(file_2)])
            self.assertEqual(unindexed, [str(Path(temp_dir) / "UnindexedFolder")])

    def test_scan_wallpaper_folder_slow_finds_media_and_honors_stop_check(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "sub").mkdir()
            f1 = root / "a.mp4"
            f2 = root / "sub" / "b.jpg"
            ignore = root / "readme.txt"
            f1.write_bytes(b"0")
            f2.write_bytes(b"0")
            ignore.write_text("hi", encoding="utf-8")

            found = usage_float_module._scan_wallpaper_folder_slow(
                root, throttle_every=1, throttle_sleep=0.0
            )
            self.assertEqual(found, [f1, f2])

            stopped = usage_float_module._scan_wallpaper_folder_slow(
                root, stop_check=lambda: True
            )
            self.assertEqual(stopped, [])

    def test_large_directory_cached_lookup_and_grouping_is_fast(self) -> None:
        import time

        root_a = Path(r"E:\LargeWardrobe\Originals")
        folder_key = usage_float_module._wallpaper_path_key(root_a)
        raw_files = [
            str(root_a / f"Category_{i % 12}" / f"img_{i:05d}.png")
            for i in range(10500)
        ]
        index_cache = {
            folder_key: {
                "folder": str(root_a),
                "files": raw_files,
                "scanned_at": 1700000000.0,
            }
        }
        # Warm up parsed path cache once
        media_first, uncached = usage_float_module._cached_wallpaper_media_for_folders(
            [str(root_a)],
            index_cache,
        )
        self.assertEqual(len(media_first), 10500)
        self.assertEqual(uncached, [])

        t0 = time.perf_counter()
        media_second, _ = usage_float_module._cached_wallpaper_media_for_folders(
            [str(root_a)],
            index_cache,
        )
        dirs = usage_float_module._wallpaper_media_directories(
            media_second,
            [str(root_a)],
            {str(root_a): 1},
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(len(dirs), 12)
        self.assertEqual(sum(count for _d, count in dirs), 10500)
        self.assertLess(elapsed_ms, 150.0)

        with TemporaryDirectory() as temp_dir:
            playlist_path = Path(temp_dir) / "wallpaper.m3u"
            t1 = time.perf_counter()
            usage_float_module._write_wallpaper_playlist(media_second, playlist_path)
            write_ms = (time.perf_counter() - t1) * 1000.0
            lines = playlist_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(
                len(lines),
                1 + usage_float_module.WALLPAPER_PLAYLIST_MAX_ITEMS,
            )
            self.assertLess(write_ms, 150.0)

    def test_settings_wallpaper_directory_list_does_not_jitter_on_refresh_or_scroll(self) -> None:
        source = Path(usage_float_module.__file__).read_text(encoding="utf-8")
        self.assertIn("def _configure_font_if_changed(", source)
        self.assertIn("content_host.pack_propagate(False)", source)
        self.assertIn("wp_content_host.pack_propagate(False)", source)
        self.assertIn("def _bind_scrollable_canvas(", source)
        self.assertIn("notify_start=False", source)




class BrowserWebVideoWallpaperTests(unittest.TestCase):
    def test_dropped_wallpaper_urls_parses_links_moz_url_shortcuts_and_html(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            shortcut = root / "bili.url"
            shortcut.write_text(
                "[InternetShortcut]\nIconIndex=0\nURL=https://www.bilibili.com/video/BV1xx411c7mD\n",
                encoding="utf-8",
            )
            html_file = root / "local_player.html"
            html_file.write_text("<html><body><video src='a.mp4'></video></body></html>", encoding="utf-8")
            mp4_file = root / "clip.mp4"
            mp4_file.write_bytes(b"00")

            urls = usage_float_module._dropped_wallpaper_urls(
                [
                    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    "https://www.bilibili.com/video/BV1Vbnn6iEfG\n哔哩哔哩视频标题",
                    "www.bilibili.com/video/BV1ab411c7mD",
                    str(shortcut),
                    str(html_file),
                    str(mp4_file),
                    "not a url at all",
                ]
            )

        self.assertEqual(
            urls[:4],
            [
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "https://www.bilibili.com/video/BV1Vbnn6iEfG",
                "https://www.bilibili.com/video/BV1ab411c7mD",
                "https://www.bilibili.com/video/BV1xx411c7mD",
            ],
        )
        self.assertEqual(len(urls), 5)
        self.assertTrue(urls[4].startswith("file:///"))
        self.assertTrue(urls[4].endswith("/local_player.html"))

    def test_choose_ole_drop_effect_accepts_browser_link_and_explorer_copy(self) -> None:
        # DROPEFFECT_COPY = 1, DROPEFFECT_MOVE = 2, DROPEFFECT_LINK = 4
        self.assertEqual(usage_float_module._choose_ole_drop_effect(1 | 4), 1)
        self.assertEqual(usage_float_module._choose_ole_drop_effect(4), 4)
        self.assertEqual(usage_float_module._choose_ole_drop_effect(2), 2)
        self.assertEqual(usage_float_module._choose_ole_drop_effect(0), 1)

    def test_build_browser_wallpaper_command_uses_app_mode_and_isolated_profile(self) -> None:
        cmd = usage_float_module._build_browser_wallpaper_command(
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            "https://www.bilibili.com/video/BV1Vbnn6iEfG",
            Path(r"C:\Temp\uf-profile"),
            width=1080,
            height=1080,
            audio_enabled=False,
        )
        self.assertIn("--app=https://www.bilibili.com/video/BV1Vbnn6iEfG", cmd)
        self.assertIn(r"--user-data-dir=C:\Temp\uf-profile", cmd)
        self.assertIn("--remote-debugging-port=0", cmd)
        self.assertIn("--autoplay-policy=no-user-gesture-required", cmd)
        self.assertIn("--window-size=1080,1080", cmd)
        self.assertIn("--mute-audio", cmd)

    def test_browser_web_video_player_queues_controls_and_cleans_up_on_stop(self) -> None:
        player = usage_float_module._BrowserWebVideoPlayer()
        fake_proc = unittest.mock.MagicMock()
        fake_proc.poll.return_value = None
        fake_proc.pid = 999999
        with TemporaryDirectory() as temp_dir:
            profile_dir = Path(temp_dir) / "web-video-test"
            profile_dir.mkdir()
            player.process = fake_proc
            player.profile_dir = profile_dir

            self.assertTrue(player.running)
            self.assertTrue(player.set_muted(True))
            self.assertTrue(player.set_paused(True))
            self.assertTrue(player.seek(-5.0))
            self.assertTrue(player.adjust_volume(5))
            self.assertFalse(player._muted)
            self.assertEqual(len(player._pending_js), 4)

            # stop() ends only processes proven ours: no taskkill /T by pid (the pid may be reused).
            with patch.object(usage_float_module.subprocess, "run") as mock_run, \
                    patch.object(usage_float_module, "_list_profile_processes", return_value=[]):
                player.stop()
                self.assertFalse(player.running)
                for _ in range(30):
                    if not profile_dir.exists():
                        break
                    import time
                    time.sleep(0.02)
                self.assertFalse(profile_dir.exists())
                fake_proc.terminate.assert_called_once()
                mock_run.assert_not_called()


    def test_dropped_regular_video_loops_single_file_without_playlist(self) -> None:
        player = usage_float_module._MpvWallpaperPlayer()
        fake_proc = unittest.mock.MagicMock()
        fake_proc.poll.return_value = None
        dropped = Path(r"D:\Media\dropped.mp4")
        other = Path(r"D:\Media\other.mp4")
        with patch.object(usage_float_module.subprocess, "Popen", return_value=fake_proc) as mock_popen:
            ok, err = player.start(
                Path(r"C:\tools\mpv.exe"),
                12345,
                [dropped, other],
                preferred_first=dropped,
                keep_order=True,
                loop_file=True,
            )
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertEqual(player.last_order, [dropped])
        cmd = mock_popen.call_args.args[0]
        self.assertIn("--loop-file=inf", cmd)
        self.assertIn(str(dropped), cmd)
        self.assertFalse(any(arg.startswith("--playlist=") for arg in cmd))

    def test_dropped_wallpaper_urls_extracts_cf_html_and_ignores_static_cover_images(self) -> None:
        cf_html_card = (
            "Version:0.9\r\n"
            "StartHTML:00000100\r\n"
            "EndHTML:00000300\r\n"
            "SourceURL:https://www.bilibili.com/\r\n"
            "<html><body><!--StartFragment-->"
            '<a href="//www.bilibili.com/video/BV1Vbnn6iEfG?spm_id_from=333.1007">'
            '<img src="https://i0.hdslb.com/bfs/archive/cover123.avif">'
            "</a>"
            "<!--EndFragment--></body></html>"
        )
        urls = usage_float_module._dropped_wallpaper_urls(
            [
                "https://i0.hdslb.com/bfs/archive/cover123.avif",
                cf_html_card,
            ]
        )
        self.assertEqual(
            urls,
            [
                "https://www.bilibili.com/video/BV1Vbnn6iEfG?spm_id_from=333.1007",
                "https://www.bilibili.com/",
            ],
        )

    def test_dropped_wallpaper_urls_falls_back_to_cf_html_source_url_on_video_page(self) -> None:
        cf_html_selection = (
            "Version:0.9\r\n"
            "SourceURL:https://www.bilibili.com/video/BV1xx411c7mD\r\n"
            "<html><body><!--StartFragment--><span>视频标题文字</span><!--EndFragment--></body></html>"
        )
        urls = usage_float_module._dropped_wallpaper_urls([cf_html_selection])
        self.assertEqual(urls, ["https://www.bilibili.com/video/BV1xx411c7mD"])

    def test_browser_window_drop_tracker_detects_moved_browser_window_released_on_target(self) -> None:
        tracker = usage_float_module._BrowserWindowDropTracker(min_move_px=16)
        target = (1000, 200, 1260, 400)
        # Start dragging browser window on main screen
        tracker.update_down(
            fg_hwnd=0x2094C,
            is_browser=True,
            window_rect=(100, 100, 900, 700),
            cursor_pos=(400, 115),
        )
        # Move window toward target (same width=800, height=600)
        tracker.update_down(
            fg_hwnd=0x2094C,
            is_browser=True,
            window_rect=(800, 220, 1600, 820),
            cursor_pos=(1100, 235),
        )
        self.assertTrue(tracker.moved)
        result = tracker.finish_up(cursor_pos=(1100, 235), target_rect=target)
        self.assertEqual(result, (0x2094C, (100, 100, 900, 700), True))
        self.assertFalse(tracker.active)

    def test_browser_window_drop_tracker_ignores_window_resize_or_release_outside(self) -> None:
        tracker = usage_float_module._BrowserWindowDropTracker(min_move_px=16)
        target = (1000, 200, 1260, 400)
        # Resize left edge without moving whole window
        tracker.update_down(
            fg_hwnd=0x2094C,
            is_browser=True,
            window_rect=(100, 100, 900, 700),
            cursor_pos=(100, 300),
        )
        tracker.update_down(
            fg_hwnd=0x2094C,
            is_browser=True,
            window_rect=(50, 100, 900, 700),
            cursor_pos=(1100, 300),
        )
        self.assertFalse(tracker.moved)
        self.assertIsNone(tracker.finish_up(cursor_pos=(1100, 300), target_rect=target))


class FloatingMenuStackingTests(unittest.TestCase):
    def test_show_menu_guards_floating_topmost_restack_while_popup_is_open(self) -> None:
        import tkinter as tk
        from types import SimpleNamespace
        from unittest import mock

        captured: dict[str, object] = {}

        def fake_mainloop(root, *args, **kwargs):
            frame = sys._getframe(1)
            scope = frame.f_locals
            state = scope["state"]
            menu = scope["menu"]
            stack_text_above_plate = scope["stack_text_above_plate"]
            enforce_window_band = scope["enforce_window_band"]
            do_quit = scope["do_quit"]

            state["panel_active"] = False
            state["display_mode"] = usage_float_module.DISPLAY_MODE_FLOAT
            state["always_on_top"] = True
            stack_text_above_plate()

            seen_menu_open: list[bool] = []
            swp_calls: list[tuple[int, int]] = []

            def fake_tk_popup(_x: int, _y: int) -> None:
                seen_menu_open.append(bool(state.get("menu_open")))
                if sys.platform == "win32":
                    import ctypes
                    orig_swp = ctypes.windll.user32.SetWindowPos

                    def spy_swp(hwnd, insert_after, x, y, cx, cy, flags):
                        h_val = int(getattr(hwnd, "value", hwnd) or 0)
                        ia_val = int(getattr(insert_after, "value", insert_after) or 0)
                        if ia_val in (-1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF):
                            ia_val = -1
                        swp_calls.append((h_val, ia_val))
                        return orig_swp(hwnd, insert_after, x, y, cx, cy, flags)

                    with mock.patch.object(ctypes.windll.user32, "SetWindowPos", side_effect=spy_swp):
                        stack_text_above_plate()
                        enforce_window_band()
                else:
                    stack_text_above_plate()
                    enforce_window_band()

            with mock.patch.object(menu, "tk_popup", side_effect=fake_tk_popup), \
                    mock.patch.object(menu, "grab_release"):
                res = scope["show_menu"](SimpleNamespace(x_root=120, y_root=140))

            captured["res"] = res
            captured["seen_menu_open"] = seen_menu_open
            captured["menu_open_after"] = bool(state.get("menu_open"))
            captured["swp_calls"] = swp_calls
            captured["layer_hwnds"] = dict(scope["layer_hwnds"])
            do_quit()

        with TemporaryDirectory() as temp_dir, \
                patch.object(usage_float_module, "CONFIG_PATH", Path(temp_dir) / "config.json"), \
                patch.object(usage_float_module, "fetch_all", return_value=[]), \
                patch.object(usage_float_module.threading.Thread, "start"), \
                patch.object(tk.Tk, "mainloop", fake_mainloop):
            usage_float_module.run_ui()

        self.assertEqual(captured.get("res"), "break")
        self.assertEqual(captured.get("seen_menu_open"), [True])
        self.assertFalse(captured.get("menu_open_after"))
        if sys.platform == "win32":
            layer_hwnds = captured["layer_hwnds"]
            hud_hwnds = {int(layer_hwnds.get("text", 0)), int(layer_hwnds.get("plate", 0))}
            # Neither text_hwnd nor plate_hwnd may be re-inserted at HWND_TOPMOST (-1)
            # while the context menu is open, or they will cover the #32768 popup menu.
            topmost_hud_calls = [
                (hwnd, ia) for (hwnd, ia) in captured["swp_calls"]
                if hwnd in hud_hwnds and ia == -1
            ]
            self.assertEqual(topmost_hud_calls, [])


class SharedGrokDisplayTests(unittest.TestCase):
    def test_retired_bot_meter_is_removed_from_saved_settings(self):
        order, enabled, disabled = usage_float_module.resolve_provider_config(
            ['grok', 'grok-bot'], ['grok-bot'], ['grok-bot', 'grok'])
        self.assertNotIn('grok-bot', order + enabled + disabled)
        self.assertIn('grok', enabled)

    def test_either_runner_keeps_one_ordinary_grok_meter_and_one_fetch(self):
        native = usage_float_module
        reset = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        for selected, disabled in ((['grok'], ['grok-bot']), (['grok-bot'], ['grok']),
                                   (['grok', 'grok-bot'], [])):
            with self.subTest(selected=selected):
                _, enabled, _ = native.resolve_provider_config(selected, disabled, selected)
                with patch.object(native, 'provider_available', side_effect=lambda name: name == 'grok'):
                    active = native.active_providers(enabled)
                self.assertEqual(active, ['grok'])
                item = native.ProviderUsage(provider_id='grok', display_name='grok',
                    fetched_at=datetime.now(timezone.utc).isoformat(),
                    windows=[native.UsageWindow('credits', 'Quota', 56, reset)])
                with TemporaryDirectory() as directory, \
                     patch.object(native, 'CACHE_PATH', Path(directory) / 'usage.json'), \
                     patch.object(native, 'discover_claude_homes', return_value={}), \
                     patch.object(native, 'discover_codex_accounts', return_value={}), \
                     patch.object(native, 'discover_metered_usd_accounts', return_value={}), \
                     patch.object(native, 'provider_poll_seconds', return_value=300), \
                     patch.object(native, 'provider_credential_key', return_value=None), \
                     patch.object(native, 'fetch_grok_usage', return_value=item) as fetch:
                    observations = native.collect_local_usage(selected, force=True)
                fetch.assert_called_once()
                rows = native.iter_display_rows(observations, enabled)
                self.assertEqual([(r.provider_id, r.title, r.used_pct, r.resets_at) for r in rows],
                                 [('grok', 'grok', 56, reset)])


class SettingsWindowStatusTests(unittest.TestCase):
    """Settings → 用量 says when a checked row has no window in the account's latest reading."""

    @staticmethod
    def _reading(provider_id, *window_ids):
        native = usage_float_module
        return native.ProviderUsage(
            provider_id=provider_id,
            display_name=provider_id,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            windows=[native.UsageWindow(wid, wid, 10.0) for wid in window_ids],
        )

    def test_items_without_window_follow_the_reading(self):
        native = usage_float_module
        pool = self._reading('claude-2', 'seven_day', 'five_hour')
        agy_free = self._reading('antigravity', 'gemini-weekly', '3p-weekly')
        missing = native.items_without_window([pool, agy_free])
        self.assertEqual(set(missing), {'claude-2:fable', 'antigravity:gemini-5h', 'antigravity:3p-5h'})
        self.assertEqual(missing['antigravity:gemini-5h'], ('gemini-weekly', '3p-weekly'))
        # Back on a paid tier: the 5h windows return and nothing is missing for that account.
        agy_paid = self._reading('antigravity', 'gemini-weekly', 'gemini-5h', '3p-weekly', '3p-5h')
        self.assertEqual(set(native.items_without_window([agy_paid])), set())
        # No reading, or a failed one without windows: nothing is known, nothing is flagged.
        failed = native.ProviderUsage(provider_id='claude-2', display_name='claude-2', error='boom')
        self.assertEqual(native.items_without_window([failed]), {})
        self.assertEqual(native.items_without_window([]), {})

    def test_items_without_window_matches_the_float_rows(self):
        native = usage_float_module
        claude = self._reading('claude', 'weekly_fable', 'seven_day')  # Ultra: no 5h window
        codex = self._reading('codex', 'five_hour', 'usage')
        grok = self._reading('grok', 'credits')
        missing = native.items_without_window([claude, codex, grok])
        self.assertEqual(set(missing), {'claude:5h'})
        shown = {native.display_item(row) for row in native.iter_display_rows([claude, codex, grok])}
        self.assertTrue(set(missing).isdisjoint(shown))

    def test_settings_badge_and_lazy_tabs(self):
        import tkinter as tk
        from unittest import mock

        native = usage_float_module
        items = ['claude-2:fable', 'claude-2:7d', 'antigravity:gemini-weekly', 'antigravity:gemini-5h']
        captured: dict[str, object] = {}
        errors: list[object] = []

        def badges(win):
            out = {}
            stack = [win]
            while stack:
                widget = stack.pop()
                children = widget.winfo_children()
                stack.extend(children)
                labels = [c for c in children if isinstance(c, tk.Label)]
                if isinstance(widget, tk.Frame) and len(children) == 4 and len(labels) == 4:
                    out[str(labels[1].cget('text'))] = str(labels[3].cget('text'))
            return out

        def descendants(widget):
            return sum(1 + descendants(c) for c in widget.winfo_children())

        def fake_mainloop(root, *args, **kwargs):
            scope = sys._getframe(1).f_locals
            state = scope['state']
            try:
                with mock.patch.object(tk.Wm, 'deiconify'), mock.patch.object(tk.Misc, 'focus_set'), \
                        mock.patch.object(tk.Misc, 'lift'):
                    state['providers'] = [
                        self._reading('claude-2', 'seven_day', 'five_hour'),
                        self._reading('antigravity', 'gemini-weekly', '3p-weekly'),
                    ]
                    scope['open_settings']()
                    win = state['settings_win']
                    win.update_idletasks()
                    captured['first'] = badges(win)

                    state['providers'] = [
                        self._reading('claude-2', 'seven_day', 'five_hour'),
                        self._reading('antigravity', 'gemini-weekly', 'gemini-5h', '3p-weekly', '3p-5h'),
                    ]
                    state['settings_readings_changed']()
                    captured['window_back'] = badges(win)

                    state['providers'] = []
                    state['settings_readings_changed']()
                    captured['no_reading'] = badges(win)

                    # Only the shown tab is built at open; the wallpaper tab is built on first selection.
                    captured['scan_callback_before'] = state.get('wallpaper_scan_callback')
                    before = descendants(win)
                    win._select_settings_tab('动态壁纸')
                    captured['grew'] = descendants(win) - before
                    captured['scan_callback_after'] = state.get('wallpaper_scan_callback')
                    win._select_settings_tab('用量')

                    # Closing with the other tabs never built keeps their settings untouched.
                    win.tk.call(win.protocol('WM_DELETE_WINDOW'))
                    captured['closed'] = state.get('settings_win') is None
                    captured['saved'] = json.loads(native.CONFIG_PATH.read_text(encoding='utf-8'))
            finally:
                scope['do_quit']()

        with TemporaryDirectory() as temp_dir:
            config = Path(temp_dir) / 'config.json'
            config.write_text(json.dumps({
                'language': 'zh', 'providers': items, 'provider_order': items,
                'provider_columns': [items[:2], items[2:]], 'font_size': 11,
            }), encoding='utf-8')
            with patch.object(native, 'CONFIG_PATH', config), \
                    patch.object(native, 'fetch_all', return_value=[]), \
                    patch.object(native, 'provider_available', return_value=True), \
                    patch.object(native, '_report_tk_callback_exception',
                                 side_effect=lambda *exc: errors.append(exc)), \
                    patch.object(native.threading.Thread, 'start'), \
                    patch.object(tk.Tk, 'mainloop', fake_mainloop):
                native.run_ui()

        self.assertEqual(errors, [])
        first = captured['first']
        self.assertEqual(first['Claude 2 fable 7d'], '无此窗口')
        # Enabled checkboxes already convey readiness; only exceptional states need a badge.
        self.assertEqual(first['Claude 2 7d'], '')
        self.assertEqual(first['agy gemini 5h'], '无此窗口')
        self.assertEqual(first['agy gemini 7d'], '')
        self.assertEqual(captured['window_back']['agy gemini 5h'], '')
        self.assertEqual(captured['window_back']['Claude 2 fable 7d'], '无此窗口')
        self.assertEqual(captured['no_reading']['Claude 2 fable 7d'], '')
        self.assertIsNone(captured['scan_callback_before'])
        self.assertGreater(captured['grew'], 20)
        self.assertTrue(callable(captured['scan_callback_after']))
        self.assertTrue(captured['closed'])
        self.assertEqual(captured['saved']['font_size'], 11)
        self.assertTrue(set(items) <= set(captured['saved']['providers']))


class LocalAccountLayoutTests(unittest.TestCase):
    """Settings -> Usage layout lists the rows of accounts this machine has. Saved choices outlive an absent account."""

    CODEX = ["codex:7d", "codex:5h"]
    CODEX_2 = ["codex-2:7d", "codex-2:5h"]
    CLAUDE = ["claude:fable", "claude:7d", "claude:5h"]
    CLAUDE_3 = ["claude-3:fable", "claude-3:7d", "claude-3:5h"]
    AGY = list(usage_float_module.ANTIGRAVITY_DISPLAY_ITEMS)

    def fake_machine(self, accounts, *, extra_rows=(), calls=None):
        """Discovery and the local credential check answer from ``accounts``; no real home is read."""
        from contextlib import ExitStack

        native = usage_float_module
        stack = ExitStack()
        self.addCleanup(stack.close)
        temporary = Path(stack.enter_context(TemporaryDirectory()))
        present = accounts  # a set the test may change in place

        def available(pid):
            account = native.provider_fetch_id(pid)
            if calls is not None:
                calls.append(account)
            return account in present

        def codex_accounts():
            return {
                pid: native.CodexAccount(pid, pid, temporary / pid)
                for pid in present if pid == "codex" or pid.startswith("codex-")
            }

        def claude_homes():
            homes = {"claude": temporary / "claude"}
            homes.update({pid: temporary / pid for pid in present if pid.startswith("claude-")})
            return homes

        stack.enter_context(patch.object(native, "provider_available", side_effect=available))
        stack.enter_context(patch.object(
            native, "discovered_default_providers",
            side_effect=lambda: [*DEFAULT_PROVIDERS, *extra_rows]))
        stack.enter_context(patch.object(native, "discover_codex_accounts", side_effect=codex_accounts))
        stack.enter_context(patch.object(native, "discover_claude_homes", side_effect=claude_homes))
        stack.enter_context(patch.object(native, "_read_paseo_providers", return_value={}))
        stack.enter_context(patch.dict(native.os.environ, {
            "AGENTCOMPASS_ACCOUNTS_OVERRIDE": str(temporary / "accounts-override.json"),
            "PASEO_CONFIG": str(temporary / "paseo.json"),
        }))
        stack.enter_context(patch.object(native, "CONFIG_PATH", temporary / "config.json"))
        return temporary

    # The shipped list orders rows; it puts none on the layout.

    def test_shipped_list_adds_no_row_of_an_absent_account(self):
        native = usage_float_module
        self.fake_machine({"codex"})
        self.assertEqual(native.resolve_provider_config([], [], []), ([], [], []))
        order, enabled, disabled = native.resolve_provider_config(["codex"], [], ["codex"])
        self.assertEqual(order, self.CODEX)
        self.assertEqual(enabled, self.CODEX)
        self.assertEqual(disabled, [])

    def test_rows_of_a_present_account_join_in_shipped_order(self):
        native = usage_float_module
        self.fake_machine({"codex", "codex-2", "codex-3", "claude", "grok", "usd"})
        # First run: nothing saved; detected accounts in the shipped order, then the accounts it does not name.
        order, enabled, disabled = native.resolve_provider_config([], [], [], present=[
            "usd", "grok", "claude:5h", "codex-3:7d", "claude:fable", "codex:5h", "claude:7d", "codex:7d",
            "codex-3:5h",
        ])
        expected = [*self.CODEX, "codex-3:7d", "codex-3:5h", "grok", *self.CLAUDE, "usd"]
        self.assertEqual(order, expected)
        self.assertEqual(enabled, expected)
        self.assertEqual(disabled, [])
        # A second Codex account joins under the first.
        order, enabled, disabled = native.resolve_provider_config(
            ["claude", "codex", "grok"], [], ["claude", "codex", "grok"], present=[*self.CODEX_2],
        )
        self.assertEqual(order, [*self.CLAUDE, *self.CODEX, *self.CODEX_2, "grok"])
        self.assertEqual(enabled, order)
        # A saved row keeps its place and stays off; the account's other row joins it.
        order, enabled, disabled = native.resolve_provider_config(
            ["codex"], ["codex-2:5h"], ["codex", "codex-2:5h"], present=[*self.CODEX_2],
        )
        self.assertEqual(order, [*self.CODEX, *self.CODEX_2])
        self.assertEqual(disabled, ["codex-2:5h"])

    def test_first_run_adopts_detected_accounts_for_the_float(self):
        native = usage_float_module
        self.fake_machine({"codex", "claude", "grok"})
        cfg = native.load_config()
        self.assertEqual((cfg["providers"], cfg["provider_order"], cfg["disabled_providers"]), ([], [], []))
        self.assertTrue(native.adopt_present_rows(cfg, ["grok", *self.CLAUDE, *self.CODEX]))
        self.assertEqual(cfg["provider_order"], [*self.CODEX, "grok", *self.CLAUDE])
        self.assertEqual(cfg["providers"], cfg["provider_order"])
        self.assertEqual(sum(cfg["provider_columns"], []), cfg["provider_order"])
        self.assertFalse(native.adopt_present_rows(cfg, [*self.CODEX]))
        # Switched off, then seen again: still off.
        cfg["providers"] = [pid for pid in cfg["providers"] if pid != "grok"]
        cfg["disabled_providers"] = ["grok"]
        self.assertFalse(native.adopt_present_rows(cfg, ["grok"]))
        self.assertNotIn("grok", cfg["providers"])

    def _readings(self, *accounts):
        native = usage_float_module
        reset = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        windows = {
            "codex": [native.UsageWindow("usage", "7d", 10, reset), native.UsageWindow("five_hour", "5h", 10, reset)],
            "claude": [native.UsageWindow("weekly_fable", "fable", 10, reset),
                       native.UsageWindow("seven_day", "7d", 10, reset),
                       native.UsageWindow("five_hour", "5h", 10, reset)],
            "grok": [native.UsageWindow("credits", "Quota", 10, reset)],
        }
        now = datetime.now(timezone.utc).isoformat()
        return [native.ProviderUsage(pid, pid, fetched_at=now, windows=windows[pid]) for pid in accounts]

    def test_first_run_float_shows_detected_accounts_in_shipped_order(self):
        import ast
        from types import SimpleNamespace
        from unittest.mock import Mock

        native = usage_float_module
        self.fake_machine({"grok", "claude", "codex"})
        cfg = native.load_config()
        tree = ast.parse(Path(native.__file__).read_text(encoding="utf-8"))
        run_ui = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_ui")
        callbacks = [n for n in run_ui.body if isinstance(n, ast.FunctionDef)
                     and n.name in ("refresh_async", "apply_data", "shown_items")]
        state = {"providers": [], "refreshing": False}
        scope = dict(vars(native), state=state, cfg=cfg,
                     root=SimpleNamespace(after=lambda delay, callback: callback()),
                     render_footer=Mock(), render=Mock(),
                     threading=SimpleNamespace(Thread=lambda target, **kw: SimpleNamespace(start=target)))
        exec(compile(ast.Module(body=callbacks, type_ignores=[]), native.__file__, "exec"), scope)
        with patch.object(native, "fetch_display_usage",
                          side_effect=lambda selected, previous, force: self._readings("grok", "claude", "codex")):
            scope["refresh_async"](force=True)
        self.assertEqual(scope["shown_items"](), [*self.CODEX, "grok", *self.CLAUDE])
        rows = native.iter_display_rows(state["providers"], scope["shown_items"]())
        self.assertEqual(list(dict.fromkeys(row.provider_id for row in rows)), ["codex", "grok", "claude"])

    def test_once_prints_detected_accounts_on_first_run(self):
        import contextlib
        import io

        native = usage_float_module
        self.fake_machine({"grok", "codex"})
        out = io.StringIO()
        with patch.object(native, "refresh_usage", side_effect=lambda selected: self._readings("grok", "codex")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(native.main(["once"]), 0)
        self.assertEqual([line.split("  ")[0] for line in out.getvalue().splitlines()],
                         ["codex 7d", "codex 5h", "grok"])

    def test_the_float_turns_on_a_new_account_but_not_a_row_switched_off(self):
        native = usage_float_module
        self.fake_machine({"codex", "codex-2"})
        active = native.active_providers(
            ["codex:7d", "codex:5h"], include_discovered=True, disabled=["codex-2:5h"])
        self.assertEqual(active, [*self.CODEX, "codex-2:7d"])

    # Hidden rows keep their place.

    def test_hidden_rows_follow_the_row_they_followed(self):
        merge = usage_float_module.merge_hidden_rows
        full = (["a", "h1", "b"], ["h0", "c", "h2"])
        # "b" moves to the top of the right column; "h1" stays after "a", "h0" at the top of the right column.
        self.assertEqual(merge(*full, ["a"], ["b", "c"]), (["a", "h1"], ["h0", "b", "c", "h2"]))
        # "a" moves to the end of the right column; the hidden row after it goes with it.
        self.assertEqual(merge(*full, ["b"], ["c", "a"]), (["b"], ["h0", "c", "h2", "a", "h1"]))
        # Nothing moved: nothing changes.
        self.assertEqual(merge(*full, ["a", "b"], ["c"]), full)

    # A row no account kind can have.

    def test_rows_of_no_kind_are_named_from_the_registries(self):
        native = usage_float_module
        temporary = self.fake_machine(set())
        rows = [
            *self.CODEX_2, "codex-5:7d", *self.CLAUDE_3, *self.AGY, "grok", "pi", "opencode", "codex-5",
            "work:7d", "usd", "llmproxy", "grok:7d", "codex-2:fable", "antigravity:other", "gone:5h",
        ]
        dropped = ["llmproxy", "grok:7d", "codex-2:fable", "antigravity:other", "gone:5h"]
        (temporary / "paseo.json").write_text(json.dumps({"agents": {"providers": {
            "work": {"extends": "codex", "enabled": False},
        }}}), encoding="utf-8")
        (temporary / "accounts-override.json").write_text(json.dumps({"accounts": {
            "usd": {"billing": "metered", "disabled": True},
            "llmproxy": {"billing": "subscription"},
        }}), encoding="utf-8")
        self.assertEqual(native.rows_of_no_kind(rows), dropped)
        # A registry that cannot be read decides nothing: its rows stay.
        (temporary / "accounts-override.json").write_text("{", encoding="utf-8")
        (temporary / "paseo.json").write_text("{", encoding="utf-8")
        self.assertEqual(native.rows_of_no_kind(rows), ["grok:7d", "codex-2:fable", "antigravity:other"])

    def test_save_drops_rows_of_no_kind_and_keeps_an_absent_account(self):
        native = usage_float_module
        temporary = self.fake_machine({"codex"})
        (temporary / "accounts-override.json").write_text(json.dumps({"accounts": {}}), encoding="utf-8")
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh",
            "llm_proxy_provider_id": "llmproxy",
            "provider_order": [*self.CODEX, *self.CODEX_2, "llmproxy"],
            "providers": [*self.CODEX, "codex-2:7d", "llmproxy"],
            "disabled_providers": ["codex-2:5h"],
            "provider_columns": [[*self.CODEX, "llmproxy"], [*self.CODEX_2]],
        }), encoding="utf-8")
        try:
            cfg = native.load_config()
            self.assertTrue(native.float_status_line())
            native.save_config(cfg)
            saved = json.loads((temporary / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(native.float_status_line(), "")
        finally:
            native._OBSOLETE_SETTINGS_KEYS = []
            native._OBSOLETE_SETTINGS_PROVIDER = None
        self.assertNotIn("llm_proxy_provider_id", saved)
        self.assertEqual(saved["provider_order"], [*self.CODEX, *self.CODEX_2])
        self.assertEqual(saved["providers"], [*self.CODEX, "codex-2:7d"])
        self.assertEqual(saved["disabled_providers"], ["codex-2:5h"])
        self.assertEqual(saved["provider_columns"], [[*self.CODEX], [*self.CODEX_2]])

    # The scan.

    def test_scan_checks_each_account_once(self):
        native = usage_float_module
        calls: list[str] = []
        self.fake_machine({"codex", "claude"}, calls=calls)
        rows = native.scan_providers(["codex:7d"], ["codex:7d", "claude:7d"])
        self.assertEqual(len(calls), len(set(calls)))
        self.assertEqual(set(calls), {native.provider_fetch_id(row["id"]) for row in rows})
        self.assertEqual([row["id"] for row in rows if row["available"]],
                         ["codex:7d", "claude:7d", "codex:5h", "claude:fable", "claude:5h"])

    # The page.

    def _run_settings(self, actions, *, before_open=None, background_scan=False):
        """Open Settings -> Usage in a run_ui whose window is never shown, then run ``actions(page)``.

        ``before_open(scope)`` runs first. With ``background_scan`` the scan Settings starts at open runs at once
        on this thread and delivers at once; other threads still do not start.
        """
        import tkinter as tk
        from unittest import mock

        native = usage_float_module
        errors: list[object] = []
        roots: list[object] = []

        def start(thread):
            if not background_scan or thread.name != "settings-provider-scan":
                return
            root = roots[-1]
            root.after = lambda _ms, func=None, *args: func(*args)
            try:
                thread.run()
            finally:
                del root.after

        class Page:
            def __init__(self, scope, win):
                self.scope, self.state, self.win = scope, scope["state"], win

            def widgets(self, kind):
                out, stack = [], [self.win]
                while stack:
                    widget = stack.pop()
                    stack.extend(widget.winfo_children())
                    if isinstance(widget, kind):
                        out.append(widget)
                return out

            def _bars(self):
                for frame in self.widgets(tk.Frame):
                    labels = [c for c in frame.winfo_children() if isinstance(c, tk.Label)]
                    if len(labels) == 4 and frame.winfo_manager() == "grid":
                        info = frame.grid_info()
                        yield int(info["column"]), int(info["row"]), labels

            def rows(self):
                """(title, badge, checkbox) of the rows on the board, left column then right, top to bottom."""
                placed = sorted(
                    (column, row, str(labels[1].cget("text")), str(labels[3].cget("text")),
                     str(labels[0].cget("text")))
                    for column, row, labels in self._bars()
                )
                return [(title, badge, check) for _c, _r, title, badge, check in placed]

            def columns(self):
                cols: tuple[list, list] = ([], [])
                for column, row, labels in self._bars():
                    cols[column].append((row, str(labels[1].cget("text"))))
                return [[title for _r, title in sorted(col)] for col in cols]

            def header(self):
                for label in self.widgets(tk.Label):
                    text = str(label.cget("text"))
                    if text.startswith("已启用"):
                        return text
                return None

            def empty_text(self):
                texts = []
                for frame in self.widgets(tk.Frame):
                    children = frame.winfo_children()
                    if (frame.winfo_manager() == "grid" and len(children) == 1
                            and isinstance(children[0], tk.Label)):
                        texts.append(str(children[0].cget("text")))
                return texts

            def press(self, text):
                for button in self.widgets(tk.Button):
                    if str(button.cget("text")) == text:
                        button.invoke()
                        self.win.update_idletasks()
                        return
                raise AssertionError(f"no button {text!r}")

            def saved(self):
                return json.loads(native.CONFIG_PATH.read_text(encoding="utf-8"))

        def fake_mainloop(root, *args, **kwargs):
            scope = sys._getframe(1).f_locals
            roots.append(root)
            try:
                with mock.patch.object(tk.Wm, "deiconify"), mock.patch.object(tk.Misc, "focus_set"), \
                        mock.patch.object(tk.Misc, "lift"):
                    if before_open is not None:
                        before_open(scope)
                    scope["open_settings"]()
                    win = scope["state"]["settings_win"]
                    win.update_idletasks()
                    actions(Page(scope, win))
            finally:
                scope["do_quit"]()

        with patch.object(native, "fetch_all", return_value=[]), \
                patch.object(native, "_report_tk_callback_exception",
                             side_effect=lambda *exc: errors.append(exc)), \
                patch.object(native.threading.Thread, "start", autospec=True, side_effect=start), \
                patch.object(tk.Tk, "mainloop", fake_mainloop):
            native.run_ui()
        self.assertEqual(errors, [])

    def test_layout_page_lists_the_accounts_this_machine_has(self):
        accounts = {"codex", "codex-2", "grok", "claude", "antigravity"}
        calls: list[str] = []
        temporary = self.fake_machine(accounts, extra_rows=self.CLAUDE_3, calls=calls)
        (temporary / "accounts-override.json").write_text(json.dumps({"accounts": {}}), encoding="utf-8")
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh",
            "provider_order": [*self.CODEX, *self.CODEX_2, "grok", *self.CLAUDE, "llmproxy"],
            "providers": [*self.CODEX, "codex-2:7d", "grok", "claude:7d", "claude:5h", "llmproxy"],
            "disabled_providers": ["codex-2:5h", "claude:fable"],
            "provider_columns": [
                ["codex:7d", "codex-2:7d", "codex-2:5h", "codex:5h", "llmproxy"],
                ["grok", *self.CLAUDE],
            ],
        }), encoding="utf-8")
        seen: dict[str, object] = {}

        def actions(page):
            # Every account of the shipped list is here; Antigravity is new and joins at the scan.
            page.press("⟳ 扫描可用账号")
            seen["all"] = page.rows()
            seen["all_header"] = page.header()
            seen["all_saved"] = page.saved()
            calls.clear()
            page.state["settings_readings_changed"]()
            seen["redraw_checks"] = list(calls)

            # One Codex account only.
            accounts.clear()
            accounts.add("codex")
            page.press("⟳ 扫描可用账号")
            seen["codex"] = page.rows()
            seen["codex_header"] = page.header()
            page.press("⇄ 自动均分两列")
            seen["codex_columns"] = page.columns()
            seen["codex_saved"] = page.saved()

            # No account at all.
            accounts.clear()
            page.press("⟳ 扫描可用账号")
            seen["none"] = page.rows()
            seen["none_header"] = page.header()
            seen["none_empty"] = page.empty_text()

            # The second Codex account is back and a new Claude account was added while the page is open.
            accounts.update({"codex", "codex-2", "claude-3"})
            page.press("⟳ 扫描可用账号")
            seen["back"] = page.rows()
            seen["back_columns"] = page.columns()
            seen["back_saved"] = page.saved()

        self._run_settings(actions)

        agy = ["agy gemini 7d", "agy gemini 5h", "agy claude 7d", "agy claude 5h"]
        titles = [title for title, _badge, _check in seen["all"]]
        self.assertEqual(sorted(titles), sorted([
            "Codex 7d", "Codex 5h", "Codex 2 7d", "Codex 2 5h", "Grok", "fable 7d", "claude 7d", "claude 5h", *agy]))
        self.assertNotIn("llmproxy", titles)
        self.assertTrue(all(badge == "" for _title, badge, _check in seen["all"]))
        self.assertEqual(seen["all_header"], "已启用 10 / 12（左 7 · 右 3） · 已扫描")
        self.assertTrue(set(self.AGY) <= set(seen["all_saved"]["providers"]))
        self.assertEqual(seen["redraw_checks"], [])

        self.assertEqual(seen["codex"], [("Codex 7d", "", "☑"), ("Codex 5h", "", "☑")])
        self.assertEqual(seen["codex_header"], "已启用 2 / 2（左 2 · 右 0） · 已扫描")
        self.assertEqual(seen["codex_columns"], [["Codex 7d"], ["Codex 5h"]])
        saved = seen["codex_saved"]
        # The absent accounts keep their rows, their on/off and their places; the row of no kind is gone.
        for key in ("provider_order", "providers", "disabled_providers"):
            self.assertNotIn("llmproxy", saved[key])
        self.assertNotIn("llmproxy", sum(saved["provider_columns"], []))
        self.assertEqual(saved["disabled_providers"], ["codex-2:5h", "claude:fable"])
        self.assertTrue({"codex-2:7d", "grok", "claude:7d", "claude:5h", *self.AGY} <= set(saved["providers"]))
        left, right = saved["provider_columns"]
        self.assertEqual(left[:3], ["codex:7d", "codex-2:7d", "codex-2:5h"])
        # Hidden rows that followed "Codex 5h" moved with it to the right column.
        self.assertEqual(right, ["grok", *self.CLAUDE, "codex:5h", *self.AGY])

        self.assertEqual(seen["none"], [])
        self.assertEqual(seen["none_header"], "已启用 0 / 0（左 0 · 右 0） · 已扫描")
        self.assertEqual(seen["none_empty"], ["暂无数据"])

        self.assertEqual(seen["back_columns"][0][:3], ["Codex 7d", "Codex 2 7d", "Codex 2 5h"])
        self.assertIn(("Codex 2 5h", "", "☐"), seen["back"])
        back_titles = [title for title, _badge, _check in seen["back"]]
        self.assertTrue({"Claude 3 fable 7d", "Claude 3 7d", "Claude 3 5h"} <= set(back_titles))
        self.assertNotIn("Grok", back_titles)
        self.assertTrue(set(self.CLAUDE_3) <= set(seen["back_saved"]["providers"]))
        self.assertIn("grok", seen["back_saved"]["providers"])
        self.assertEqual(seen["back_saved"]["disabled_providers"], ["codex-2:5h", "claude:fable"])

    def test_first_run_page_lists_detected_accounts_in_shipped_order(self):
        accounts = {"grok", "claude", "codex"}
        self.fake_machine(accounts)
        seen: dict[str, object] = {}

        def actions(page):
            seen["before_scan"] = page.empty_text()
            page.press("⟳ 扫描可用账号")
            seen["some"] = page.columns()

        self._run_settings(actions)
        # Nothing saved and no scan delivered yet: not "暂无数据" (the empty state is for a scan that found nothing).
        self.assertEqual(seen["before_scan"], ["加载中…"])
        self.assertEqual(seen["some"], [["Codex 7d", "Codex 5h", "Grok"], ["fable 7d", "claude 7d", "claude 5h"]])

    def test_first_run_page_with_every_account_reads_in_shipped_order(self):
        self.fake_machine({"codex", "codex-2", "grok", "claude", "antigravity"})
        seen: dict[str, object] = {}

        def actions(page):
            page.press("⟳ 扫描可用账号")
            seen["columns"] = page.columns()

        self._run_settings(actions)
        self.assertEqual(seen["columns"], [
            ["Codex 7d", "Codex 5h", "Codex 2 7d", "Codex 2 5h", "Grok", "fable 7d"],
            ["claude 7d", "claude 5h", "agy gemini 7d", "agy gemini 5h", "agy claude 7d", "agy claude 5h"],
        ])

    # Review follow-up.

    def _float_scope(self, cfg):
        """refresh_async, apply_data and shown_items of run_ui, run without a window or threads."""
        import ast
        from types import SimpleNamespace
        from unittest.mock import Mock

        native = usage_float_module
        tree = ast.parse(Path(native.__file__).read_text(encoding="utf-8"))
        run_ui = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_ui")
        callbacks = [n for n in run_ui.body if isinstance(n, ast.FunctionDef)
                     and n.name in ("refresh_async", "apply_data", "shown_items")]
        scope = dict(vars(native), state={"providers": [], "refreshing": False}, cfg=cfg,
                     root=SimpleNamespace(after=lambda delay, callback: callback()),
                     render_footer=Mock(), render=Mock(),
                     threading=SimpleNamespace(Thread=lambda target, **kw: SimpleNamespace(start=target)))
        exec(compile(ast.Module(body=callbacks, type_ignores=[]), native.__file__, "exec"), scope)
        return scope

    def _paseo_account(self, temporary, pid):
        """A Claude account under its own name, as Paseo declares it; its rows are registered for this test only."""
        native = usage_float_module
        for patcher in (patch.dict(native.PROVIDER_DISPLAY_ITEMS), patch.dict(native.PROVIDER_LABELS)):
            patcher.start()
            self.addCleanup(patcher.stop)
        native._register_claude_display_items(pid)
        homes = native.discover_claude_homes.side_effect
        native.discover_claude_homes.side_effect = lambda: {**homes(), pid: temporary / pid}
        return list(native.PROVIDER_DISPLAY_ITEMS[pid])

    def test_a_registry_that_is_not_there_removes_nothing(self):
        native = usage_float_module
        temporary = self.fake_machine(set())
        paseo, override = temporary / "paseo.json", temporary / "accounts-override.json"
        rows = ["work:7d", "wclaude:fable", "usd", "llmproxy", "grok:7d"]
        declared_paseo = {"agents": {"providers": {
            "work": {"extends": "codex"}, "wclaude": {"extends": "claude", "enabled": False}}}}
        declared_override = {"accounts": {"usd": {"billing": "metered"}}}
        other_paseo = {"agents": {"providers": {"other": {"extends": "codex"}}}}
        other_override = {"accounts": {"other": {"billing": "metered"}}}
        cases = [
            ("both missing", None, None, ["grok:7d"]),
            ("both unreadable", "{", "{", ["grok:7d"]),
            ("both of a shape this program cannot read", {"agents": []}, {"accounts": []}, ["grok:7d"]),
            ("both an empty object", {}, {}, rows[:]),
            ("both without the entries", other_paseo, other_override, rows[:]),
            ("both with the entries", declared_paseo, declared_override, ["llmproxy", "grok:7d"]),
            ("Paseo missing, override without usd", None, other_override, ["usd", "llmproxy", "grok:7d"]),
            ("override missing, Paseo without work", other_paseo, None, ["work:7d", "wclaude:fable", "grok:7d"]),
        ]
        for label, paseo_doc, override_doc, dropped in cases:
            with self.subTest(label):
                for path, doc in ((paseo, paseo_doc), (override, override_doc)):
                    path.unlink(missing_ok=True)
                    if doc is not None:
                        path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
                self.assertEqual(native.rows_of_no_kind(rows), dropped)

    def test_a_save_without_registries_keeps_every_account_row(self):
        native = usage_float_module
        temporary = self.fake_machine({"codex"})
        order = [*self.CODEX, "work:7d", "work:5h", "usd", "llmproxy"]
        native.save_config({"provider_order": order, "providers": [*self.CODEX, "work:7d", "usd", "llmproxy"],
                            "disabled_providers": ["work:5h"],
                            "provider_columns": [[*self.CODEX, "work:7d"], ["usd", "work:5h", "llmproxy"]]})
        saved = json.loads((temporary / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["provider_order"], order)
        self.assertEqual(saved["disabled_providers"], ["work:5h"])
        self.assertEqual(saved["provider_columns"], [[*self.CODEX, "work:7d"], ["usd", "work:5h", "llmproxy"]])

    def test_the_float_adopts_accounts_not_rows(self):
        native = usage_float_module
        temporary = self.fake_machine({"codex", "claude", "grok", "team-backup"})
        team = self._paseo_account(temporary, "team-backup")
        base = [*self.CODEX, *self.CLAUDE]
        two = [row for row in team if not row.endswith(":fable")]
        # As another program writes it: the account's 7d and 5h rows only, no columns.
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh", "provider_order": base + two, "providers": base + two, "disabled_providers": []}),
            encoding="utf-8")
        cfg = native.load_config()
        reset = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        team_reading = native.ProviderUsage("team-backup", "team-backup", fetched_at=datetime.now(timezone.utc).isoformat(),
                                            windows=[native.UsageWindow("weekly_fable", "fable", 10, reset)])
        scope = self._float_scope(cfg)
        with patch.object(native, "fetch_display_usage", side_effect=lambda selected, previous, force: [
                *self._readings("codex", "claude", "grok"), team_reading]):
            scope["refresh_async"](force=True)
        self.assertEqual([row for row in cfg["provider_order"] if row.startswith("team-backup")], two)
        self.assertIn("grok", cfg["providers"])  # an account none of whose rows was saved joins
        # once: the same.
        cfg = native.load_config()
        with patch.object(native, "load_config", return_value=cfg), \
                patch.object(native, "refresh_usage", side_effect=lambda selected: [
                    *self._readings("codex", "grok"), team_reading]), \
                patch("sys.stdout"):
            native.main(["once"])
        self.assertEqual([row for row in cfg["provider_order"] if row.startswith("team-backup")], two)
        self.assertIn("grok", cfg["providers"])

    def test_the_scan_button_completes_a_partly_saved_account_and_the_background_scan_does_not(self):
        native = usage_float_module
        accounts = {"codex", "team-backup"}
        temporary = self.fake_machine(accounts)
        team = self._paseo_account(temporary, "team-backup")
        native.discovered_default_providers.side_effect = lambda: [*DEFAULT_PROVIDERS, *team]
        two = [row for row in team if not row.endswith(":fable")]
        order = [*self.CODEX, *two]
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh", "provider_order": order, "providers": order, "disabled_providers": []}),
            encoding="utf-8")
        seen: dict[str, object] = {}

        def actions(page):
            seen["opened"] = [row for row in page.scope["cfg"]["provider_order"] if row.startswith("team-backup")]
            page.press("⟳ 扫描可用账号")
            seen["scanned"] = page.saved()

        self._run_settings(actions, background_scan=True)
        self.assertEqual(seen["opened"], two)
        saved = seen["scanned"]
        self.assertEqual([row for row in saved["provider_order"] if row.startswith("team-backup")], team)
        self.assertIn(team[0], saved["providers"])

    def test_a_reading_shows_an_account_the_last_scan_missed(self):
        native = usage_float_module
        accounts = {"codex"}
        temporary = self.fake_machine(accounts)
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh", "provider_order": self.CODEX, "providers": self.CODEX, "disabled_providers": [],
            "provider_columns": [self.CODEX, []]}), encoding="utf-8")
        seen: dict[str, object] = {}

        def actions(page):
            page.press("⟳ 扫描可用账号")
            accounts.add("claude")  # signs in while Settings is open; the cached scan still says no
            cfg = page.scope["cfg"]
            before = native.layout_lists(cfg)
            after = dict(before)
            self.assertTrue(native.adopt_present_rows(after, [*self.CODEX, *self.CLAUDE]))
            page.scope["apply_data"](self._readings("codex", "claude"), after, before)
            page.win.update_idletasks()
            seen["rows"] = [title for title, _badge, _check in page.rows()]

        self._run_settings(actions)
        self.assertEqual(sorted(seen["rows"]), sorted(["Codex 7d", "Codex 5h", "fable 7d", "claude 7d", "claude 5h"]))

    def _saved_six(self, temporary):
        left, right = ["codex:7d", "codex:5h", "grok"], list(self.CLAUDE)
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh", "provider_order": left + right, "providers": left + right, "disabled_providers": [],
            "provider_columns": [left, right]}), encoding="utf-8")
        return ["Codex 7d", "Codex 5h", "Grok", "fable 7d", "claude 7d", "claude 5h"]

    def test_before_its_first_scan_the_page_shows_the_saved_rows(self):
        temporary = self.fake_machine({"codex", "grok", "claude"})
        titles = self._saved_six(temporary)
        seen: dict[str, object] = {}

        def actions(page):
            seen["rows"] = [title for title, _badge, _check in page.rows()]
            seen["header"] = page.header()
            seen["empty"] = page.empty_text()

        self._run_settings(actions)  # no reading, and the background scan has not delivered
        self.assertEqual(seen["rows"], titles)
        self.assertEqual(seen["header"], "已启用 6 / 6（左 3 · 右 3）")
        self.assertNotIn("暂无数据", seen["empty"])

    def test_a_failed_background_scan_is_logged_and_the_saved_rows_shown(self):
        native = usage_float_module
        temporary = self.fake_machine({"codex", "grok", "claude"})
        titles = self._saved_six(temporary)
        seen: dict[str, object] = {}

        def before_open(scope):
            # An earlier scan of this process said none of these accounts was there.
            scope["state"]["provider_scan_cache"] = {
                pid: {"id": pid, "label": pid, "available": False}
                for pid in ["codex:7d", "codex:5h", "grok", *self.CLAUDE]}

        def actions(page):
            seen["rows"] = [title for title, _badge, _check in page.rows()]

        with patch.object(native, "scan_providers", side_effect=OSError("discovery failed")):
            self._run_settings(actions, before_open=before_open, background_scan=True)
        self.assertEqual(seen["rows"], titles)
        log = (temporary / "error.log").read_text(encoding="utf-8")
        self.assertIn("discovery failed", log)
        self.assertIn("settings account scan", log)

    def test_a_new_account_joins_the_column_shorter_on_the_page(self):
        native = usage_float_module
        self.fake_machine({"codex", "claude", "grok"})
        hidden = ["claude-2:fable", "claude-2:7d", "claude-2:5h", *self.CODEX_2, *self.AGY[:2]]
        left, right = [*self.CODEX, *hidden], list(self.CLAUDE)
        cfg = {"provider_order": left + right, "providers": left + right, "disabled_providers": [],
               "provider_columns": [left, right]}
        self.assertTrue(native.adopt_present_rows(cfg, [*self.CODEX, *self.CLAUDE, "grok"]))
        new_left, new_right = cfg["provider_columns"]
        # Two rows show on the left and three on the right; the hidden rows on the left do not count.
        self.assertEqual(new_left, [*left, "grok"])
        self.assertEqual(new_right, right)

    def test_adoption_keeps_a_disabled_row_and_a_hidden_row(self):
        native = usage_float_module
        self.fake_machine({"codex", "grok"})
        order = [*self.CODEX, *self.CODEX_2]
        cfg = {"provider_order": order, "providers": ["codex:7d", "codex-2:7d"],
               "disabled_providers": ["codex:5h", "codex-2:5h"], "provider_columns": [order[:2], order[2:]]}
        self.assertTrue(native.adopt_present_rows(cfg, [*self.CODEX, "grok"]))
        self.assertEqual(cfg["provider_order"][:4], order)
        self.assertEqual(cfg["providers"], ["codex:7d", "codex-2:7d", "grok"])
        self.assertEqual(cfg["disabled_providers"], ["codex:5h", "codex-2:5h"])
        self.assertEqual(cfg["provider_columns"][0][:2], order[:2])
        self.assertEqual(cfg["provider_columns"][1][:2], order[2:])

    def test_a_scan_and_an_adoption_during_a_drag_lose_nothing(self):
        native = usage_float_module
        accounts = {"codex", "codex-2"}
        temporary = self.fake_machine(accounts)
        order = [*self.CODEX, *self.CODEX_2]
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh", "provider_order": order, "providers": order, "disabled_providers": ["codex-2:5h"],
            "provider_columns": [order[:2], order[2:]]}), encoding="utf-8")
        seen: dict[str, object] = {}

        def actions(page):
            page.press("⟳ 扫描可用账号")
            bar = next(labels for _c, _r, labels in page._bars() if labels[1].cget("text") == "Codex 5h")
            bar[1].event_generate("<ButtonPress-1>", rootx=0, rooty=0)
            bar[1].event_generate("<B1-Motion>", rootx=100000, rooty=100000)
            accounts.discard("codex-2")
            accounts.add("claude")
            page.press("⟳ 扫描可用账号")  # during the drag: Codex 2 leaves, Claude joins
            cfg = page.scope["cfg"]
            before = native.layout_lists(cfg)
            after = dict(before)
            accounts.add("grok")
            self.assertTrue(native.adopt_present_rows(after, [*self.CODEX, *self.CLAUDE, "grok"]))
            page.scope["apply_data"](self._readings("codex", "claude", "grok"), after, before)
            bar[1].event_generate("<ButtonRelease-1>", rootx=100000, rooty=100000)
            page.win.update_idletasks()
            seen["saved"] = page.saved()
            seen["rows"] = [title for title, _badge, _check in page.rows()]

        self._run_settings(actions)
        saved = seen["saved"]
        rows = saved["provider_order"]
        self.assertEqual(len(rows), len(set(rows)))
        self.assertEqual(sorted(rows), sorted(sum(saved["provider_columns"], [])))
        self.assertTrue({*order, *self.CLAUDE, "grok"} <= set(rows))
        self.assertEqual(saved["disabled_providers"], ["codex-2:5h"])
        self.assertIn("Codex 5h", seen["rows"])
        self.assertNotIn("Codex 2 7d", seen["rows"])

    def test_a_grok_saved_only_under_its_retired_name_keeps_its_row(self):
        native = usage_float_module
        temporary = self.fake_machine({"codex", "grok"})
        (temporary / "accounts-override.json").write_text(json.dumps({"accounts": {}}), encoding="utf-8")
        (temporary / "config.json").write_text(json.dumps({
            "language": "zh", "provider_order": ["codex:7d", "grok-bot", "codex:5h"],
            "providers": ["codex:7d", "grok-bot", "codex:5h"], "disabled_providers": [],
            "provider_columns": [["codex:7d", "grok-bot"], ["codex:5h"]]}), encoding="utf-8")
        cfg = native.load_config()
        loaded = native.layout_lists(cfg)
        native.save_config(cfg)
        saved = native.layout_lists(json.loads((temporary / "config.json").read_text(encoding="utf-8")))
        for lists in (loaded, saved):
            self.assertEqual(lists["provider_order"], ["codex:7d", "grok", "codex:5h"])
            self.assertEqual(lists["providers"], ["codex:7d", "grok", "codex:5h"])
            self.assertEqual(lists["disabled_providers"], [])
            self.assertEqual(lists["provider_columns"], [["codex:7d", "grok"], ["codex:5h"]])


def _run_floating_ui(config: dict, monitors_fn, body) -> None:
    """Run the real floating UI against a temporary config and fake displays.

    ``body`` gets run_ui's local scope inside the mocked mainloop; the window
    is never shown to the user's desktop because no mainloop ever runs.
    """
    import tkinter as tk

    def fake_mainloop(root, *args, **kwargs):
        scope = sys._getframe(1).f_locals
        try:
            # Mapped but fully transparent: Tk still tracks the position, and
            # nothing is visible or focused on the user's desktop.
            scope["root"].attributes("-alpha", 0.0)
            if scope.get("bg_layer") is not None:
                scope["bg_layer"].attributes("-alpha", 0.0)
            body(scope)
        finally:
            scope["do_quit"]()

    with TemporaryDirectory() as temp_dir, \
            patch.object(usage_float_module, "CONFIG_PATH", Path(temp_dir) / "config.json"), \
            patch.object(usage_float_module, "fetch_all", return_value=[]), \
            patch.object(usage_float_module.threading.Thread, "start"), \
            patch.object(usage_float_module, "_enumerate_monitors", side_effect=monitors_fn), \
            patch.object(tk.Tk, "mainloop", fake_mainloop):
        (Path(temp_dir) / "config.json").write_text(json.dumps(config), encoding="utf-8")
        usage_float_module.run_ui()


class FloatingPlacementTests(unittest.TestCase):
    # Fake displays. The windows are made fully transparent for the checks.
    OFF = 0
    PRIMARY = usage_float_module.MonitorInfo(
        device=r"\\.\DISPLAY1", name="Primary", x=0, y=0, width=1920, height=1080,
        work_x=0, work_y=0, work_width=1920, work_height=1040,
        monitor_id="MON1", primary=True,
    )
    SECONDARY = usage_float_module.MonitorInfo(
        device=r"\\.\DISPLAY2", name="Secondary", x=1920, y=0, width=1920, height=1080,
        work_x=1920, work_y=0, work_width=1920, work_height=1040,
        monitor_id="MON2",
    )

    def test_remembered_position_on_a_monitor_is_kept_as_given(self) -> None:
        # The float hangs past the right edge, but its corner is on the monitor.
        anchor = usage_float_module._resolve_floating_anchor(
            1900, 300, 335, 230, [((0, 0, 1920, 1080), (0, 0, 1920, 1040))]
        )
        self.assertEqual(anchor, (1900, 300))

    def test_position_in_the_taskbar_strip_of_a_connected_display_is_kept(self) -> None:
        # Top-left below the work area (taskbar) but still on the display.
        anchor = usage_float_module._resolve_floating_anchor(
            1000, 1050, 335, 230, [((0, 0, 1920, 1080), (0, 0, 1920, 1040))]
        )
        self.assertEqual(anchor, (1000, 1050))

    def test_position_on_no_monitor_is_placed_on_a_visible_one(self) -> None:
        # The display this position was on has gone, so the window is shown on
        # the remaining one; the remembered position itself is not changed here.
        anchor = usage_float_module._resolve_floating_anchor(
            2100, 300, 335, 230, [((0, 0, 1920, 1080), (0, 0, 1920, 1040))]
        )
        self.assertEqual(anchor, (1920 - 335 - 40, 48))

    def test_float_returns_to_its_position_after_the_display_comes_back(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        seen: dict[str, object] = {}
        displays = [self.PRIMARY, self.SECONDARY]
        off = self.OFF

        def body(scope) -> None:
            state = scope["state"]
            sync = scope["_sync_display_runtime"]
            root = scope["root"]
            displays[:] = [self.PRIMARY]  # the secondary display is gone
            sync()
            root.update_idletasks()
            seen["while_gone"] = (root.winfo_x(), root.winfo_y())
            seen["card_width"] = int(state["card_width"])
            displays[:] = [self.PRIMARY, self.SECONDARY]  # and back again
            sync()
            root.update_idletasks()
            seen["after_return"] = (root.winfo_x(), root.winfo_y())
            seen["remembered"] = (state["floating_x"], state["floating_y"])

        _run_floating_ui(
            {"x": off + 2100, "y": off + 300},
            lambda: list(displays),
            body,
        )
        off = self.OFF
        self.assertEqual(seen["while_gone"], (off + 1920 - seen["card_width"] - 40, off + 48))
        self.assertEqual(seen["after_return"], (off + 2100, off + 300))
        self.assertEqual(seen["remembered"], (off + 2100, off + 300))

    def test_switching_display_mode_keeps_the_remembered_position(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        seen: dict[str, object] = {}

        def body(scope) -> None:
            state = scope["state"]
            root = scope["root"]
            root.geometry("+500+500")  # displaced, as a gone display leaves it
            root.update_idletasks()
            scope["set_display_mode"](usage_float_module.DISPLAY_MODE_FLOAT, persist=False)
            root.update_idletasks()
            seen["remembered"] = (state["floating_x"], state["floating_y"])
            seen["saved"] = (scope["cfg"]["x"], scope["cfg"]["y"])

        _run_floating_ui({"x": 27, "y": 298}, lambda: [self.PRIMARY], body)
        self.assertEqual(seen["remembered"], (27, 298))
        self.assertEqual(seen["saved"], (27, 298))

    def test_resize_while_displaced_saves_the_remembered_position(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        seen: dict[str, object] = {}

        def body(scope) -> None:
            root = scope["root"]
            root.geometry("+500+500")  # displaced
            root.update_idletasks()
            scope["state"]["resize_active"] = True
            scope["stop_resize"](None)
            seen["saved"] = (scope["cfg"]["x"], scope["cfg"]["y"])

        _run_floating_ui({"x": 27, "y": 298}, lambda: [self.PRIMARY], body)
        self.assertEqual(seen["saved"], (27, 298))

    def test_placement_check_does_not_enumerate_displays_when_nothing_moved(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        seen: dict[str, int] = {}
        calls = [0]

        def monitors():
            calls[0] += 1
            return [self.PRIMARY]

        def body(scope) -> None:
            root = scope["root"]
            root.update_idletasks()
            before = calls[0]
            for _ in range(5):
                scope["enforce_floating_placement"]()
            seen["enumerations"] = calls[0] - before

        _run_floating_ui({"x": 27, "y": 298}, monitors, body)
        self.assertEqual(seen["enumerations"], 0)

    def test_window_moved_by_the_system_is_put_back_on_its_timer(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows only")
        import ctypes

        seen: dict[str, object] = {}
        off = self.OFF

        def body(scope) -> None:
            root = scope["root"]
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            # A move made outside Tk, as Windows does it: no geometry call.
            ctypes.windll.user32.SetWindowPos(hwnd, 0, off + 100, off + 100, 0, 0, 0x0001 | 0x0004 | 0x0010)
            root.update()
            seen["moved"] = (root.winfo_x(), root.winfo_y())
            scope["enforce_floating_placement"]()
            root.update_idletasks()
            seen["after"] = (root.winfo_x(), root.winfo_y())

        _run_floating_ui(
            {"x": off + 27, "y": off + 298},
            lambda: [self.PRIMARY],
            body,
        )
        self.assertEqual(seen["moved"], (off + 100, off + 100))
        self.assertEqual(seen["after"], (off + 27, off + 298))

    def test_warm_settings_reopens_fast_syncs_state_and_rebuilds_on_language_change(self) -> None:
        import time
        import tkinter as tk
        from unittest import mock

        seen: dict[str, object] = {}
        monitors_now = [self.PRIMARY]
        primary_lbl = usage_float_module._monitor_label(self.PRIMARY)
        secondary_lbl = usage_float_module._monitor_label(self.SECONDARY)

        def find_comboboxes(widget) -> list:
            out = []
            for child in widget.winfo_children():
                if child.winfo_class() == "TCombobox":
                    out.append(child)
                out.extend(find_comboboxes(child))
            return out

        def body(scope) -> None:
            state = scope["state"]
            root = scope["root"]
            with mock.patch.object(tk.Wm, "deiconify"), mock.patch.object(tk.Misc, "focus_set"), \
                    mock.patch.object(tk.Misc, "lift"), mock.patch.object(usage_float_module, "save_config"):
                scope["open_settings"](initial_tab="悬浮窗")
                win1 = state["settings_win"]
                win1.update_idletasks()
                win1.tk.call(win1.protocol("WM_DELETE_WINDOW"))
                seen["closed_none"] = state.get("settings_win") is None
                seen["warm_kept"] = state.get("_warm_settings_win") is win1

                state["font_size"] = 14
                t0 = time.perf_counter()
                scope["open_settings"](initial_tab="悬浮窗")
                seen["reopen_ms"] = (time.perf_counter() - t0) * 1000
                win2 = state["settings_win"]
                seen["reused"] = win2 is win1
                # Closing after external state change preserves the synced font_size instead of reverting.
                win2.tk.call(win2.protocol("WM_DELETE_WINDOW"))
                seen["preserved_font"] = scope["cfg"]["font_size"]

                # Hotplugging a monitor before reopen refreshes the Display tab combobox list.
                scope["open_settings"](initial_tab="副屏")
                win_disp = state["settings_win"]
                disp_combos_before = [
                    tuple(cb.cget("values"))
                    for cb in find_comboboxes(win_disp)
                    if primary_lbl in tuple(cb.cget("values"))
                ]
                win_disp.tk.call(win_disp.protocol("WM_DELETE_WINDOW"))
                monitors_now.append(self.SECONDARY)
                scope["open_settings"](initial_tab="副屏")
                disp_combos_after = [
                    tuple(cb.cget("values"))
                    for cb in find_comboboxes(state["settings_win"])
                    if primary_lbl in tuple(cb.cget("values"))
                ]
                seen["mon_values_before"] = disp_combos_before
                seen["mon_values_after"] = disp_combos_after
                state["settings_win"].tk.call(state["settings_win"].protocol("WM_DELETE_WINDOW"))

                # Changing language invalidates the warm window key and builds a fresh dialog.
                scope["cfg"]["language"] = "en"
                scope["open_settings"](initial_tab="用量")
                win3 = state["settings_win"]
                seen["rebuilt_on_lang"] = win3 is not win1
                root.update_idletasks()
                win3.tk.call(win3.protocol("WM_DELETE_WINDOW"))

        _run_floating_ui({"font_size": 11, "language": "zh"}, lambda: list(monitors_now), body)
        self.assertTrue(seen["closed_none"])
        self.assertTrue(seen["warm_kept"])
        self.assertTrue(seen["reused"])
        self.assertLess(seen["reopen_ms"], 15.0)
        self.assertEqual(seen["preserved_font"], 14)
        self.assertEqual(seen["mon_values_before"], [(primary_lbl,)])
        self.assertEqual(seen["mon_values_after"], [(primary_lbl, secondary_lbl)])
        self.assertTrue(seen["rebuilt_on_lang"])

    def test_panel_reuse_refreshes_detail_and_reset_targets(self) -> None:
        from datetime import datetime, timezone

        seen: dict[str, object] = {}

        def body(scope) -> None:
            state = scope["state"]
            state["panel_active"] = True
            state["panel_monitor"] = self.PRIMARY
            now = datetime.now(timezone.utc).isoformat()
            p_np = usage_float_module.ProviderUsage(
                provider_id="llmproxy",
                display_name="llmproxy",
                plan_label="metered",
                windows=[],
                error=None,
                available=False,
                stale=False,
                fetched_at=now,
                backend_kind="metered_usd",
                usage_details={"kind": "metered_usd", "query": "no_permission"},
            )
            p_to = usage_float_module.ProviderUsage(
                provider_id="llmproxy",
                display_name="llmproxy",
                plan_label="metered",
                windows=[],
                error="timeout",
                available=False,
                stale=False,
                fetched_at=now,
                backend_kind="metered_usd",
                usage_details={"kind": "metered_usd", "query": "failed", "read_error": "request timeout"},
            )
            state["providers"] = [p_np]
            scope["render"]()
            title_id_1 = id(state["panel_items"][0]["title"])
            seen["r1_details"] = [text for _, text in state.get("detail_targets", [])]

            state["providers"] = [p_to]
            scope["render"]()
            seen["r2_reused"] = id(state["panel_items"][0]["title"]) == title_id_1
            seen["r2_details"] = [text for _, text in state.get("detail_targets", [])]
            seen["r2_panel_details"] = [text for _, text in state.get("panel_detail_targets", [])]

            # Language switch while reusing widgets updates translated detail text too.
            state["providers"] = [p_np]
            scope["render"]()
            prev_lang = usage_float_module._ACTIVE_LANGUAGE
            try:
                usage_float_module._ACTIVE_LANGUAGE = "en"
                scope["render"]()
                seen["en_reused"] = id(state["panel_items"][0]["title"]) == title_id_1
                seen["en_details"] = [text for _, text in state.get("detail_targets", [])]
            finally:
                usage_float_module._ACTIVE_LANGUAGE = prev_lang

            # Reset target refresh when panel row keeps structure but changes reset target eligibility.
            p_reset_on = usage_float_module.ProviderUsage(
                provider_id="claude",
                display_name="claude",
                plan_label="max",
                windows=[usage_float_module.UsageWindow(id="seven_day", label="7d", used_pct=40.0, resets_at=None)],
                error=None,
                available=True,
                stale=False,
                fetched_at=now,
            )
            p_reset_off = usage_float_module.ProviderUsage(
                provider_id="claude",
                display_name="claude",
                plan_label="max",
                windows=[usage_float_module.UsageWindow(id="seven_day", label="7d", used_pct=40.0, resets_at=None)],
                error=None,
                available=True,
                stale=False,
                fetched_at=now,
            )
            scope["cfg"]["providers"] = ["claude:7d"]
            with patch.object(usage_float_module, "row_opens_reset_ui", return_value=True):
                state["providers"] = [p_reset_on]
                scope["render"]()
                reset_id_1 = id(state["panel_items"][0]["title"])
                seen["reset_on"] = len(state.get("reset_click_targets", []))
            with patch.object(usage_float_module, "row_opens_reset_ui", return_value=False):
                state["providers"] = [p_reset_off]
                scope["render"]()
                seen["reset_reused"] = id(state["panel_items"][0]["title"]) == reset_id_1
                seen["reset_off"] = len(state.get("reset_click_targets", []))
                seen["panel_reset_off"] = len(state.get("panel_reset_targets", []))

        _run_floating_ui({"providers": ["llmproxy"], "language": "zh"}, lambda: [self.PRIMARY], body)
        self.assertTrue(seen["r2_reused"])
        self.assertEqual(seen["r1_details"], ["无查询权限"])
        self.assertEqual(seen["r2_details"], ["request timeout"])
        self.assertEqual(seen["r2_panel_details"], ["request timeout"])
        self.assertTrue(seen["en_reused"])
        self.assertEqual(seen["en_details"], ["No permission to query usage"])
        self.assertEqual(seen["reset_on"], 1)
        self.assertTrue(seen["reset_reused"])
        self.assertEqual(seen["reset_off"], 0)
        self.assertEqual(seen["panel_reset_off"], 0)

    def test_warm_settings_reopen_syncs_shortcut_and_wallpaper_state(self) -> None:
        import tkinter as tk
        from unittest import mock

        seen: dict[str, object] = {}

        def find_by_class(widget, cls: str) -> list:
            out = []
            for child in widget.winfo_children():
                if child.winfo_class() == cls:
                    out.append(child)
                out.extend(find_by_class(child, cls))
            return out

        def body(scope) -> None:
            state = scope["state"]
            cfg = scope["cfg"]
            with mock.patch.object(tk.Wm, "deiconify"), mock.patch.object(tk.Misc, "focus_set"), \
                    mock.patch.object(tk.Misc, "lift"), mock.patch.object(usage_float_module, "save_config"):
                state["shortcut_enabled"] = True
                state["shortcut_mode"] = usage_float_module.SHORTCUT_MODE_REPEAT
                state["shortcut_key"] = "ctrl"
                state["shortcut_repeat_count"] = 2
                state["shortcut_combo"] = ["ctrl", "alt", "u"]
                scope["open_settings"](initial_tab="副屏")
                w1 = state["settings_win"]
                w1.update_idletasks()
                w1.tk.call(w1.protocol("WM_DELETE_WINDOW"))

                # External shortcut mutations while warm-cached
                state["shortcut_enabled"] = False
                state["shortcut_mode"] = usage_float_module.SHORTCUT_MODE_COMBO
                state["shortcut_key"] = "alt"
                state["shortcut_repeat_count"] = 5
                state["shortcut_combo"] = ["ctrl", "shift", "p"]
                scope["open_settings"](initial_tab="副屏")
                w2 = state["settings_win"]
                w2.update_idletasks()
                seen["shortcut_reused"] = w2 is w1
                w2.tk.call(w2.protocol("WM_DELETE_WINDOW"))
                seen["shortcut_cfg"] = (
                    cfg["shortcut_enabled"],
                    cfg["shortcut_mode"],
                    cfg["shortcut_key"],
                    cfg["shortcut_repeat_count"],
                    cfg["shortcut_combo"],
                )
                seen["shortcut_state"] = (
                    state["shortcut_enabled"],
                    state["shortcut_mode"],
                    state["shortcut_key"],
                    state["shortcut_repeat_count"],
                    state["shortcut_combo"],
                )

                # External wallpaper mutations while warm-cached
                state["wallpaper_image_seconds"] = 10
                state["wallpaper_audio"] = True
                state["wallpaper_random_mode"] = WALLPAPER_RANDOM_MODE_GLOBAL
                scope["open_settings"](initial_tab="动态壁纸")
                w3 = state["settings_win"]
                w3.update_idletasks()
                w3.tk.call(w3.protocol("WM_DELETE_WINDOW"))

                state["wallpaper_image_seconds"] = 60
                state["wallpaper_audio"] = False
                state["wallpaper_random_mode"] = WALLPAPER_RANDOM_MODE_DIRECTORY
                scope["open_settings"](initial_tab="动态壁纸")
                w4 = state["settings_win"]
                w4.update_idletasks()
                seen["wp_reused"] = w4 is w3
                seen["wp_spins"] = [sp.get() for sp in find_by_class(w4, "Spinbox")]
                w4.tk.call(w4.protocol("WM_DELETE_WINDOW"))
                seen["wp_cfg"] = (
                    cfg["wallpaper_image_seconds"],
                    cfg["wallpaper_audio"],
                    cfg["wallpaper_random_mode"],
                )
                seen["wp_state"] = (
                    state["wallpaper_image_seconds"],
                    state["wallpaper_audio"],
                    state["wallpaper_random_mode"],
                )

        _run_floating_ui(
            {
                "font_size": 11,
                "language": "zh",
                "wallpaper_image_seconds": 10,
                "wallpaper_audio": True,
                "wallpaper_random_mode": WALLPAPER_RANDOM_MODE_GLOBAL,
            },
            lambda: [self.PRIMARY],
            body,
        )
        expected_shortcut = (False, usage_float_module.SHORTCUT_MODE_COMBO, "alt", 5, ["ctrl", "shift", "p"])
        self.assertTrue(seen["shortcut_reused"])
        self.assertEqual(seen["shortcut_cfg"], expected_shortcut)
        self.assertEqual(seen["shortcut_state"], expected_shortcut)
        self.assertTrue(seen["wp_reused"])
        self.assertIn("60", seen["wp_spins"])
        self.assertEqual(seen["wp_cfg"], (60, False, WALLPAPER_RANDOM_MODE_DIRECTORY))
        self.assertEqual(seen["wp_state"], (60, False, WALLPAPER_RANDOM_MODE_DIRECTORY))

    def test_present_settings_window_resets_topmost_on_exception(self) -> None:
        from unittest import mock

        events: list[object] = []

        class FakeWindow:
            def __init__(self) -> None:
                self._updates = 0

            def deiconify(self) -> None:
                events.append("deiconify")

            def update_idletasks(self) -> None:
                self._updates += 1
                events.append(f"update_{self._updates}")
                if self._updates == 2:
                    raise RuntimeError("boom during update")

            def attributes(self, name: str, value: object) -> None:
                events.append(("attributes", name, value))

            def wm_frame(self) -> str:
                return "0x0"

            def winfo_id(self) -> int:
                return 0

            def lift(self) -> None:
                events.append("lift")

            def focus_force(self) -> None:
                events.append("focus_force")

            def focus_set(self) -> None:
                events.append("focus_set")

        def body(scope) -> None:
            present = scope["_present_settings_window"]
            with mock.patch.object(usage_float_module.sys, "platform", "win32"):
                present(FakeWindow())

        _run_floating_ui({"language": "zh"}, lambda: [self.PRIMARY], body)
        self.assertIn(("attributes", "-topmost", True), events)
        self.assertIn(("attributes", "-topmost", False), events)
        self.assertLess(
            events.index(("attributes", "-topmost", True)),
            events.index(("attributes", "-topmost", False)),
        )
        self.assertIn("lift", events)
        self.assertIn("focus_force", events)

    def test_float_metered_usd_row_keeps_left_title_visible_and_right_unclipped(self) -> None:
        from datetime import datetime, timezone

        seen: dict[str, object] = {}

        def body(scope) -> None:
            state = scope["state"]
            root = scope["root"]
            now = datetime.now(timezone.utc).isoformat()
            p1 = usage_float_module.ProviderUsage(
                provider_id="llmproxy",
                display_name="llmproxy",
                plan_label="metered",
                windows=[usage_float_module.UsageWindow(id="balance", label="", used_pct=1.0, resets_at=None)],
                error=None,
                available=True,
                stale=False,
                fetched_at=now,
                summary="已用 $123.45 / $200",
            )
            state["providers"] = [p1]
            scope["render"]()
            root.update_idletasks()
            root.update()
            item1 = state["float_items"][0]
            seen["r1"] = {
                "left_text": item1["left"].cget("text"),
                "left_w": item1["left"].winfo_width(),
                "left_req": item1["left"].winfo_reqwidth(),
                "pct_text": item1["pct"].cget("text"),
                "pct_w": item1["pct"].winfo_width(),
                "pct_req": item1["pct"].winfo_reqwidth(),
            }
            id1 = id(item1["row"])

            p2 = usage_float_module.ProviderUsage(
                provider_id="llmproxy",
                display_name="llmproxy",
                plan_label="metered",
                windows=[usage_float_module.UsageWindow(id="balance", label="", used_pct=1.0, resets_at=None)],
                error=None,
                available=True,
                stale=False,
                fetched_at=now,
                summary="已用 $150.00 / $200",
            )
            state["providers"] = [p2]
            scope["render"]()
            root.update_idletasks()
            root.update()
            item2 = state["float_items"][0]
            seen["reused"] = id(item2["row"]) == id1
            seen["r2"] = {
                "left_text": item2["left"].cget("text"),
                "left_w": item2["left"].winfo_width(),
                "left_req": item2["left"].winfo_reqwidth(),
                "pct_text": item2["pct"].cget("text"),
                "pct_w": item2["pct"].winfo_width(),
                "pct_req": item2["pct"].winfo_reqwidth(),
            }

        _run_floating_ui({"providers": ["llmproxy"], "language": "zh"}, lambda: [self.PRIMARY], body)
        for key in ("r1", "r2"):
            row = seen[key]
            self.assertGreaterEqual(row["left_w"], 40)
            self.assertGreaterEqual(row["left_w"], row["left_req"])
            self.assertGreaterEqual(row["pct_w"], row["pct_req"])
            self.assertEqual(row["left_text"], "llmproxy")
        self.assertTrue(seen["reused"])


class OpenCodeGoSqliteCredentialTests(unittest.TestCase):
    def _make_db(self, db_path: Path, rows: list[tuple[str, str, int, int]]) -> None:
        import sqlite3

        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS credential ("
                "integration_id TEXT, value TEXT, active INTEGER, time_updated INTEGER)"
            )
            conn.execute("DELETE FROM credential")
            conn.executemany(
                "INSERT INTO credential (integration_id, value, active, time_updated) VALUES (?, ?, ?, ?)",
                rows,
            )
            conn.commit()
        finally:
            conn.close()

    def _run_with_home(self, home: Path, fn, *, clear_path: bool = True):
        env_patch = {
            "HOME": str(home),
            "USERPROFILE": str(home),
        }
        if clear_path:
            env_patch["PATH"] = ""
        saved_db = os.environ.pop("OPENCODE_DB_PATH", None)
        saved_xdg = os.environ.pop("XDG_DATA_HOME", None)
        saved_cache = usage_float_module._OPENCODE_GO_CRED_CACHE
        usage_float_module._OPENCODE_GO_CRED_CACHE = None
        try:
            with patch.object(usage_float_module, "HOME", home), \
                 patch.dict(os.environ, env_patch, clear=False):
                return fn()
        finally:
            usage_float_module._OPENCODE_GO_CRED_CACHE = saved_cache
            if saved_db is not None:
                os.environ["OPENCODE_DB_PATH"] = saved_db
            if saved_xdg is not None:
                os.environ["XDG_DATA_HOME"] = saved_xdg

    def test_sqlite_filters_active_and_orders_opencode_before_opencode_go(self) -> None:
        with TemporaryDirectory() as directory:
            home = Path(directory)
            db = home / ".local" / "share" / "opencode" / "opencode.db"
            self._make_db(db, [
                ("opencode-go", json.dumps({"type": "key", "key": "go-old"}), 1, 100),
                ("opencode-go", json.dumps({"type": "key", "key": "go-new"}), 1, 200),
                ("opencode", json.dumps({"type": "key", "key": "oc-inactive"}), 0, 999),
                ("opencode", json.dumps({"type": "oauth", "access": "oc-oauth-tok", "metadata": {"orgID": "org_abc123"}}), 1, 150),
            ])
            got = self._run_with_home(home, usage_float_module._opencode_go_credential_material)
            self.assertEqual(got, "oc-oauth-tok")

            # Without an opencode login, active newer opencode-go row wins over inactive row.
            self._make_db(db, [
                ("opencode-go", json.dumps({"type": "key", "key": "go-inactive"}), 0, 999),
                ("opencode-go", json.dumps({"type": "key", "key": "go-active-old"}), 1, 10),
                ("opencode-go", json.dumps({"type": "key", "key": "go-active-new"}), 1, 50),
            ])
            got_go = self._run_with_home(home, usage_float_module._opencode_go_credential_material)
            self.assertEqual(got_go, "go-active-new")

    def test_sqlite_opens_read_only(self) -> None:
        import sqlite3

        with TemporaryDirectory() as directory:
            home = Path(directory)
            db = home / ".local" / "share" / "opencode" / "opencode.db"
            self._make_db(db, [
                ("opencode-go", json.dumps({"type": "key", "key": "ro-key"}), 1, 100),
            ])
            real_connect = sqlite3.connect
            write_errors: list[str] = []
            connect_calls: list[tuple[str, dict]] = []

            def spy_connect(target, *args, **kwargs):
                connect_calls.append((str(target), dict(kwargs)))
                conn = real_connect(target, *args, **kwargs)
                try:
                    conn.execute("CREATE TABLE _ro_probe (x INTEGER)")
                    raise AssertionError("SQLite connection was writable; expected read-only mode=ro")
                except sqlite3.OperationalError as exc:
                    write_errors.append(str(exc))
                return conn

            def run():
                with patch.object(sqlite3, "connect", side_effect=spy_connect):
                    return usage_float_module._opencode_go_credential_material()

            got = self._run_with_home(home, run)
            self.assertEqual(got, "ro-key")
            self.assertEqual(len(connect_calls), 1)
            self.assertIn("mode=ro", connect_calls[0][0])
            self.assertTrue(connect_calls[0][1].get("uri"))
            self.assertEqual(len(write_errors), 1)
            self.assertIn("readonly", write_errors[0].lower())

    def test_sqlite_cache_invalidation_and_same_size_preserved_mtime(self) -> None:
        import sqlite3

        with TemporaryDirectory() as directory:
            home = Path(directory)
            data_dir = home / ".local" / "share" / "opencode"
            db = data_dir / "opencode.db"
            self._make_db(db, [
                ("opencode-go", json.dumps({"type": "key", "key": "AAAA1111"}), 1, 100),
            ])
            real_connect = sqlite3.connect
            connect_count = 0

            def counting_connect(*args, **kwargs):
                nonlocal connect_count
                connect_count += 1
                return real_connect(*args, **kwargs)

            def run():
                with patch.object(sqlite3, "connect", side_effect=counting_connect):
                    v1 = usage_float_module._opencode_go_credential_material()
                    v1_cached = usage_float_module._opencode_go_credential_material()
                    count_after_hit = connect_count

                    # Normal update invalidates cache.
                    conn = real_connect(str(db))
                    conn.execute(
                        "UPDATE credential SET value = ?, time_updated = 200 WHERE integration_id = 'opencode-go'",
                        (json.dumps({"type": "key", "key": "CCCC3333"}),),
                    )
                    conn.commit()
                    conn.close()
                    v_normal = usage_float_module._opencode_go_credential_material()

                    # Same-size in-place mutation with preserved mtime_ns also invalidates cache.
                    st = db.stat()
                    conn = real_connect(str(db))
                    conn.execute(
                        "UPDATE credential SET value = ? WHERE integration_id = 'opencode-go'",
                        (json.dumps({"type": "key", "key": "DDDD4444"}),),
                    )
                    conn.commit()
                    conn.close()
                    os.utime(db, ns=(st.st_atime_ns, st.st_mtime_ns))
                    v_same_stamp = usage_float_module._opencode_go_credential_material()

                    # Same-size preserved-mtime mutation on auth.json fallback also invalidates cache.
                    db.unlink()
                    auth = data_dir / "auth.json"
                    auth.write_text(json.dumps({"opencode-go": {"key": "auth-1111"}}), encoding="utf-8")
                    a1 = usage_float_module._opencode_go_credential_material()
                    st_a = auth.stat()
                    auth.write_text(json.dumps({"opencode-go": {"key": "auth-2222"}}), encoding="utf-8")
                    os.utime(auth, ns=(st_a.st_atime_ns, st_a.st_mtime_ns))
                    a2 = usage_float_module._opencode_go_credential_material()

                    return (v1, v1_cached, count_after_hit, v_normal, v_same_stamp, a1, a2)

            v1, v1_cached, count_after_hit, v_normal, v_same_stamp, a1, a2 = self._run_with_home(home, run)
            self.assertEqual(v1, "AAAA1111")
            self.assertEqual(v1_cached, "AAAA1111")
            self.assertEqual(count_after_hit, 1)
            self.assertEqual(v_normal, "CCCC3333")
            self.assertEqual(v_same_stamp, "DDDD4444")
            self.assertEqual(a1, "auth-1111")
            self.assertEqual(a2, "auth-2222")

    def test_sqlite_locked_db_does_not_cache_fallback_and_recovers_on_unlock(self) -> None:
        import sqlite3

        with TemporaryDirectory() as directory:
            home = Path(directory)
            data_dir = home / ".local" / "share" / "opencode"
            db = data_dir / "opencode.db"
            self._make_db(db, [
                ("opencode-go", json.dumps({"type": "key", "key": "db-real-key"}), 1, 100),
            ])
            (data_dir / "auth.json").write_text(
                json.dumps({"opencode-go": {"key": "auth-fallback-key"}}),
                encoding="utf-8",
            )

            def run():
                lock_conn = sqlite3.connect(str(db), isolation_level=None)
                try:
                    lock_conn.execute("BEGIN EXCLUSIVE")
                    while_locked = usage_float_module._opencode_go_credential_material()
                    cache_while_locked = usage_float_module._OPENCODE_GO_CRED_CACHE
                    lock_conn.execute("ROLLBACK")
                    lock_conn.close()
                    after_unlock = usage_float_module._opencode_go_credential_material()
                    cache_after_unlock = usage_float_module._OPENCODE_GO_CRED_CACHE
                    return while_locked, cache_while_locked, after_unlock, cache_after_unlock
                finally:
                    try:
                        lock_conn.close()
                    except Exception:
                        pass

            while_locked, cache_while_locked, after_unlock, cache_after_unlock = self._run_with_home(home, run)
            self.assertEqual(while_locked, "auth-fallback-key")
            self.assertIsNone(cache_while_locked)
            self.assertEqual(after_unlock, "db-real-key")
            self.assertIsNotNone(cache_after_unlock)
            self.assertTrue(cache_after_unlock[2])

    def test_sqlite_missing_corrupt_and_bad_schema_fall_back_to_auth_json(self) -> None:
        import sqlite3

        with TemporaryDirectory() as directory:
            home = Path(directory)
            data_dir = home / ".local" / "share" / "opencode"
            data_dir.mkdir(parents=True, exist_ok=True)
            db = data_dir / "opencode.db"
            auth = data_dir / "auth.json"
            auth.write_text(json.dumps({"opencode-go": {"key": "fallback-key"}}), encoding="utf-8")

            # Missing DB
            self.assertEqual(
                self._run_with_home(home, usage_float_module._opencode_go_credential_material),
                "fallback-key",
            )

            # Corrupt DB
            db.write_bytes(b"NOT A SQLITE DATABASE" * 20)
            self.assertEqual(
                self._run_with_home(home, usage_float_module._opencode_go_credential_material),
                "fallback-key",
            )

            # Missing table
            db.unlink()
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE other (x TEXT)")
            conn.commit()
            conn.close()
            self.assertEqual(
                self._run_with_home(home, usage_float_module._opencode_go_credential_material),
                "fallback-key",
            )

            # Missing active column
            db.unlink()
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE credential (integration_id TEXT, value TEXT)")
            conn.commit()
            conn.close()
            self.assertEqual(
                self._run_with_home(home, usage_float_module._opencode_go_credential_material),
                "fallback-key",
            )

            # Empty valid DB (no active rows)
            db.unlink()
            self._make_db(db, [
                ("opencode-go", json.dumps({"type": "key", "key": "inactive-only"}), 0, 100),
            ])
            self.assertEqual(
                self._run_with_home(home, usage_float_module._opencode_go_credential_material),
                "fallback-key",
            )


if __name__ == "__main__":
    unittest.main()
