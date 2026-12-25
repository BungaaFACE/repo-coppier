from copy import deepcopy
from json import dump, load
from os.path import abspath, dirname, isdir, join
from threading import Lock

project_path = dirname(abspath(__file__))
settings_path = join(project_path, 'settings.json')

DEFAULT_SETTINGS = {
    'sync_interval_minutes': 2,
    'auto_sync': True,
    'force': False,
}

_lock = Lock()


def _normalize(raw: dict | None) -> dict:
    data = deepcopy(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        data.update({key: raw[key] for key in DEFAULT_SETTINGS if key in raw})

    try:
        interval = float(data['sync_interval_minutes'])
    except (TypeError, ValueError):
        interval = DEFAULT_SETTINGS['sync_interval_minutes']
    data['sync_interval_minutes'] = max(1, min(interval, 24 * 60))
    if data['sync_interval_minutes'] == int(data['sync_interval_minutes']):
        data['sync_interval_minutes'] = int(data['sync_interval_minutes'])

    data['auto_sync'] = bool(data['auto_sync'])
    data['force'] = bool(data['force'])
    return data


def load_settings() -> dict:
    with _lock:
        if isdir(settings_path):
            raise RuntimeError(
                f'{settings_path} is a directory. Mount a settings.json file, not a folder.'
            )
        try:
            with open(settings_path, 'r', encoding='utf-8') as settings_file:
                raw = load(settings_file)
        except FileNotFoundError:
            raw = None
        except ValueError:
            raw = None

        settings = _normalize(raw)
        if raw != settings:
            _write_unlocked(settings)
        return settings


def save_settings(data: dict) -> dict:
    settings = _normalize(data)
    with _lock:
        if isdir(settings_path):
            raise RuntimeError(
                f'{settings_path} is a directory. Mount a settings.json file, not a folder.'
            )
        _write_unlocked(settings)
    return settings


def _write_unlocked(settings: dict) -> None:
    with open(settings_path, 'w', encoding='utf-8') as settings_file:
        dump(settings, settings_file, indent=2)
        settings_file.write('\n')
