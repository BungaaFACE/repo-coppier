import os
from json import dump, load
from os.path import abspath, dirname, isdir, join
from threading import Lock

import dotenv

project_path = dirname(abspath(__file__))
env_filepath = join(project_path, '.env')
tokens_path = join(project_path, 'tokens.json')
dotenv.load_dotenv(env_filepath)

_lock = Lock()
_TOKEN_KEYS = {
    'github': 'GITHUB_TOKEN',
    'gitlab': 'GITLAB_TOKEN',
}


def _read_tokens_file() -> dict:
    if isdir(tokens_path):
        raise RuntimeError(
            f'{tokens_path} is a directory. Mount a tokens.json file, not a folder.'
        )
    try:
        with open(tokens_path, 'r', encoding='utf-8') as tokens_file:
            data = load(tokens_file)
    except FileNotFoundError:
        return {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def get_token(service: str) -> str:
    env_name = _TOKEN_KEYS.get(service)
    if not env_name:
        return ''
    with _lock:
        stored = _read_tokens_file().get(service)
    if isinstance(stored, str) and stored.strip():
        return stored.strip()
    return os.getenv(env_name, '') or ''


def get_github_token() -> str:
    return get_token('github')


def get_gitlab_token() -> str:
    return get_token('gitlab')


def mask_token(token: str) -> str:
    if not token:
        return ''
    if len(token) <= 8:
        return '*' * len(token)
    return f'{token[:4]}...{token[-4:]}'


def tokens_status() -> dict:
    return {
        service: {
            'configured': bool(get_token(service)),
            'masked': mask_token(get_token(service)),
        }
        for service in _TOKEN_KEYS
    }


def save_tokens(updates: dict) -> dict:
    with _lock:
        current = _read_tokens_file()
        for service in _TOKEN_KEYS:
            value = updates.get(service)
            if isinstance(value, str) and value.strip():
                current[service] = value.strip()
        with open(tokens_path, 'w', encoding='utf-8') as tokens_file:
            dump(current, tokens_file, indent=2)
            tokens_file.write('\n')
    return tokens_status()


# Backward-compatible names for any leftover imports.
GITHUB_TOKEN = get_github_token()
GITLAB_TOKEN = get_gitlab_token()
