import pytest

from throughline.settings.model import Settings

pytestmark = pytest.mark.gui


def test_settings_dialog_round_trip(qtbot) -> None:
    from throughline.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    dialog._opacity.setValue(60)
    dialog._compact.setChecked(True)
    dialog._hotkey_fields["next_slide"].setText("<ctrl>+<alt>+n")
    dialog._updates.setChecked(False)
    dialog._save()
    result = dialog.result_settings()
    assert result.overlay.opacity == pytest.approx(0.6)
    assert result.overlay.compact
    assert result.hotkeys.next_slide == "<ctrl>+<alt>+n"
    assert not result.check_for_updates


def test_settings_dialog_blocks_english_model_for_other_language(qtbot, monkeypatch) -> None:
    from throughline.ui.kit.feedback import Dialog
    from throughline.ui.settings_dialog import SettingsDialog

    shown = []
    monkeypatch.setattr(Dialog, "inform", lambda *args, **kwargs: shown.append(args))
    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    dialog._language.setCurrentIndex(dialog._language.findData("es"))
    dialog._save()
    assert shown
    assert dialog.result() == 0
    assert dialog.result_settings().speech.language == "en"


def test_settings_search_filters_rows_and_preview_follows_overlay(qtbot) -> None:
    from throughline.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    dialog.search.setText("opacity")
    visible = [s.key for s in dialog.sections if s.isVisibleTo(dialog)]
    assert visible == ["overlay"]
    overlay = dialog.sections[2]
    assert [r.title_text for r in overlay.rows if r.isVisibleTo(dialog)] == ["Opacity"]
    dialog.search.setText("zzz no such thing")
    assert dialog.no_results.isVisibleTo(dialog)
    dialog.search.setText("")
    assert all(s.isVisibleTo(dialog) for s in dialog.sections)
    dialog._opacity.setValue(50)
    dialog._compact.setChecked(True)
    assert dialog.preview.opacity == 0.5
    assert dialog.preview.compact


def test_overlay_preview_draws_the_real_overlay(qtbot) -> None:
    """The preview used to be a hand-painted copy that drifted from the overlay."""
    from throughline.ui.settings_dialog import OverlayPreview

    preview = OverlayPreview()
    qtbot.addWidget(preview)
    preview.set_values(opacity=0.9, text_scale=1.0, compact=False)
    normal = preview.overlay_image().toImage()
    assert not preview._overlay.isVisible()
    assert preview._overlay._current.text().startswith("Cities run up")
    preview.set_values(opacity=0.9, text_scale=1.4, compact=False)
    bigger = preview.overlay_image().toImage()
    assert bigger != normal
    preview.set_values(opacity=0.9, text_scale=1.0, compact=True)
    assert preview.overlay_image().toImage() != normal
