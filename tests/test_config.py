# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The saved settings."""

import json

import pytest

from karamws.config import (
    DEFAULT_HISTORY_LIMIT,
    MAX_HISTORY_LIMIT,
    MIN_HISTORY_LIMIT,
    AppConfig,
    config_file,
    update_saved_config,
)


def test_without_a_file_the_defaults_apply():
    config = AppConfig.load()
    assert config == AppConfig()
    assert config.respect_robots and config.notify_when_done and not config.welcome_done


def test_saved_settings_come_back():
    AppConfig(output_dir="/tmp/articles", history_limit=25, request_delay_seconds=2.5, notify_when_done=False).save()
    loaded = AppConfig.load()
    assert (loaded.output_dir, loaded.history_limit, loaded.request_delay_seconds) == ("/tmp/articles", 25, 2.5)
    assert loaded.notify_when_done is False


def test_arabic_text_is_saved_readably():
    AppConfig(output_dir="/home/محمد/Articles").save()
    assert "محمد" in config_file().read_text(encoding="utf-8")
    assert AppConfig.load().output_dir == "/home/محمد/Articles"


def test_a_field_of_the_wrong_kind_falls_back_to_its_default_and_the_rest_is_kept():
    config_file().parent.mkdir(parents=True)
    config_file().write_text(json.dumps({"history_limit": "many", "respect_robots": 1, "output_dir": "/x"}))
    loaded = AppConfig.load()
    assert loaded.history_limit == AppConfig().history_limit and loaded.respect_robots is True  # a bool refuses an int
    assert loaded.output_dir == "/x"


def test_a_file_that_is_not_an_object_is_set_aside_not_overwritten():
    config_file().parent.mkdir(parents=True)
    config_file().write_text("[1, 2, 3]")
    assert AppConfig.load() == AppConfig()
    assert config_file().with_name("config.json.broken").read_text() == "[1, 2, 3]"


def test_an_unknown_key_in_the_file_is_ignored():
    config_file().parent.mkdir(parents=True)
    config_file().write_text(json.dumps({"colour": "red", "history_limit": 30}))
    assert AppConfig.load().history_limit == 30


def test_the_old_limit_on_articles_in_a_saved_file_is_ignored_and_dropped_on_the_next_save():
    """The limit was removed when KaramWS began to take only the links of articles."""
    config_file().parent.mkdir(parents=True)
    config_file().write_text(json.dumps({"max_articles": 3, "output_dir": "/x"}))
    loaded = AppConfig.load()
    assert loaded.output_dir == "/x" and not hasattr(loaded, "max_articles")
    loaded.save()
    assert "max_articles" not in json.loads(config_file().read_text())


def test_updating_re_reads_the_file_so_that_other_changes_survive():
    AppConfig(history_limit=7).save()
    update_saved_config(notify_when_done=False)
    loaded = AppConfig.load()
    assert loaded.history_limit == 7 and loaded.notify_when_done is False


def test_updating_a_setting_that_does_not_exist_is_a_bug():
    with pytest.raises(AttributeError):
        update_saved_config(colour="red")


def test_the_engine_is_told_what_the_settings_say():
    scraper = AppConfig(request_delay_seconds=0.5, respect_robots=False, use_browser_fallback=False).scraper_config()
    assert scraper.request_delay_seconds == 0.5
    assert scraper.respect_robots is False and scraper.use_browser_fallback is False


def test_the_history_limit_is_kept_in_its_range():
    assert AppConfig().history_keep == DEFAULT_HISTORY_LIMIT
    assert AppConfig(history_limit=-5).history_keep == MIN_HISTORY_LIMIT
    assert AppConfig(history_limit=10**9).history_keep == MAX_HISTORY_LIMIT


def test_the_time_period_of_a_telegram_archive_is_saved_and_starts_as_all_time():
    fresh = AppConfig()
    assert (fresh.telegram_period, fresh.telegram_period_from, fresh.telegram_period_to) == ("all", "", "")
    AppConfig(telegram_period="custom", telegram_period_from="2026-01-01", telegram_period_to="2026-01-31").save()
    loaded = AppConfig.load()
    assert (loaded.telegram_period, loaded.telegram_period_from, loaded.telegram_period_to) == (
        "custom", "2026-01-01", "2026-01-31",
    )


def test_a_time_period_of_the_wrong_kind_in_the_file_falls_back_to_its_default():
    config_file().parent.mkdir(parents=True)
    config_file().write_text(json.dumps({"telegram_period": 7, "telegram_period_from": None, "output_dir": "/x"}))
    loaded = AppConfig.load()
    assert loaded.telegram_period == "all" and loaded.telegram_period_from == "" and loaded.output_dir == "/x"


def test_the_file_formats_of_a_telegram_archive_are_saved_and_start_as_every_kind_of_file():
    assert AppConfig().telegram_file_types == "" and AppConfig().telegram_extra_types == ""
    AppConfig(telegram_file_types="mp4,pdf", telegram_extra_types="djvu").save()
    loaded = AppConfig.load()
    assert (loaded.telegram_file_types, loaded.telegram_extra_types) == ("mp4,pdf", "djvu")
