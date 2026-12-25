from collections import deque
from datetime import datetime
from threading import Event, Lock, Thread
from time import time

from core import (
    _serialize_date,
    check_repos_status,
    create_client,
    list_mappings,
    mapping_stub,
    sync_repos,
)
from settings import load_settings


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


class SyncScheduler:
    def __init__(self):
        self._lock = Lock()
        self._wakeup = Event()
        self._stop = Event()
        self._thread: Thread | None = None
        self._manual_repo: dict | None = None
        self._manual_requested = False
        self._status_requested = False
        self._logs = deque(maxlen=300)
        self.state = {
            'running': False,
            'mode': 'idle',
            'last_started_at': None,
            'last_finished_at': None,
            'last_error': None,
            'next_sync_at': None,
            'repos': [],
            'last_results': [],
        }
        self._last_finished_ts: float | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._set_state(repos=[mapping_stub(item) for item in list_mappings()])
        self._thread = Thread(target=self._loop, name='repo-coppier-scheduler', daemon=True)
        self._thread.start()
        self.log('Scheduler started')

    def stop(self) -> None:
        self._stop.set()
        self._wakeup.set()

    def notify_settings_changed(self) -> None:
        self.log('Settings updated, applying immediately')
        self._wakeup.set()

    def reload_repositories(self) -> list[dict]:
        mappings = list_mappings()
        current_rows = {
            (row.get('name'), row.get('origin'), row.get('destination')): row
            for row in self.snapshot()['repos']
        }
        preview = []
        for mapping in mappings:
            key = (mapping['name'], mapping['origin'], mapping['destination'])
            preview.append(current_rows.get(key) or mapping_stub(mapping))
        self._set_state(repos=preview)
        self.log('Repositories file reloaded')
        try:
            self.request_status()
        except RuntimeError:
            pass
        return mappings

    def request_sync(self, repo: dict | str | None = None) -> None:
        with self._lock:
            if self.state['running']:
                raise RuntimeError('Synchronization is already running')
            self._manual_requested = True
            self._manual_repo = repo
        self._wakeup.set()

    def request_status(self) -> None:
        with self._lock:
            if self.state['running']:
                raise RuntimeError('Synchronization is already running')
            self._status_requested = True
        self._wakeup.set()

    def snapshot(self) -> dict:
        with self._lock:
            data = dict(self.state)
            data['repos'] = list(self.state['repos'])
            data['last_results'] = list(self.state['last_results'])
            data['logs'] = list(self._logs)
            return data

    def log(self, message: str) -> None:
        line = f'[{_now_iso()}] {message}'
        print(line, flush=True)
        with self._lock:
            self._logs.append(line)

    def _set_state(self, **kwargs) -> None:
        with self._lock:
            self.state.update(kwargs)

    def _loop(self) -> None:
        next_run = time()
        while not self._stop.is_set():
            settings = load_settings()
            manual = False
            status_only = False
            repo_filter = None

            with self._lock:
                if self._manual_requested:
                    manual = True
                    repo_filter = self._manual_repo
                    self._manual_requested = False
                    self._manual_repo = None
                elif self._status_requested:
                    status_only = True
                    self._status_requested = False

            if manual or status_only or (settings['auto_sync'] and time() >= next_run):
                self._run_cycle(settings, repo_filter=repo_filter, sync=not status_only)
                settings = load_settings()
                if settings['auto_sync']:
                    next_run = time() + settings['sync_interval_minutes'] * 60
                    self._set_state(next_sync_at=self._iso_from_ts(next_run))
                else:
                    next_run = time() + 24 * 60 * 60
                    self._set_state(next_sync_at=None)
                continue

            if settings['auto_sync']:
                self._set_state(next_sync_at=self._iso_from_ts(next_run), mode='idle')
                timeout = max(0.2, min(1.0, next_run - time()))
            else:
                self._set_state(next_sync_at=None, mode='idle')
                timeout = 1.0

            woke = self._wakeup.wait(timeout=timeout)
            self._wakeup.clear()
            if woke and not self._stop.is_set():
                settings = load_settings()
                if settings['auto_sync']:
                    if self._last_finished_ts is None:
                        next_run = time()
                    else:
                        next_run = self._last_finished_ts + settings['sync_interval_minutes'] * 60
                        if next_run < time():
                            next_run = time()
                    self._set_state(next_sync_at=self._iso_from_ts(next_run))
                else:
                    self._set_state(next_sync_at=None)

    def _selected_mappings(self, repo_filter: dict | str | None) -> list[dict]:
        mappings = list_mappings()
        if not repo_filter:
            return mappings
        if isinstance(repo_filter, str):
            selected = [item for item in mappings if item['name'] == repo_filter]
        else:
            selected = [
                item for item in mappings
                if item['name'] == repo_filter.get('name')
                and (not repo_filter.get('origin') or item['origin'] == repo_filter.get('origin'))
                and (not repo_filter.get('destination') or item['destination'] == repo_filter.get('destination'))
            ]
        if not selected:
            raise ValueError('Requested repository mapping was not found')
        return selected

    def _run_cycle(self, settings: dict, repo_filter: dict | str | None = None, sync: bool = True) -> None:
        self._set_state(
            running=True,
            mode='sync' if sync else 'status',
            last_started_at=_now_iso(),
            last_error=None,
        )
        action = 'sync' if sync else 'status'
        filter_name = repo_filter.get('name') if isinstance(repo_filter, dict) else repo_filter
        self.log(f'Starting {action}' + (f' for {filter_name}' if filter_name else ''))
        try:
            mappings = self._selected_mappings(repo_filter)
            current_rows = { (row.get('name'), row.get('origin'), row.get('destination')): row for row in self.snapshot()['repos'] }
            preview = []
            for mapping in list_mappings():
                key = (mapping['name'], mapping['origin'], mapping['destination'])
                preview.append(current_rows.get(key) or mapping_stub(mapping))
            self._set_state(repos=preview)

            if not mappings:
                self.log('No added repos found.')
                self._set_state(repos=[], last_results=[])
                return

            grouped: dict[tuple[str, str], list[dict]] = {}
            for mapping in mappings:
                grouped.setdefault((mapping['origin'], mapping['destination']), []).append(mapping)

            updated = {
                (row['name'], row['origin'], row['destination']): row
                for row in preview
            }
            results = []
            errors = []

            for (origin, destination), group in grouped.items():
                origin_client = destination_client = None
                try:
                    origin_client = create_client(origin)
                except Exception as e:
                    errors.append(str(e))
                try:
                    destination_client = create_client(destination)
                except Exception as e:
                    errors.append(str(e))

                if origin_client and destination_client:
                    repo_status = check_repos_status(group, origin_client, destination_client)
                else:
                    repo_status = []
                    error_text = '; '.join(errors) if errors else 'Unable to connect to git services'
                    for item in group:
                        row = mapping_stub(item, status='ERROR')
                        row['error'] = error_text
                        if origin_client:
                            try:
                                row['origin_commit'] = _serialize_date(
                                    origin_client.get_last_commit_date(item['name'])
                                ) or 'NOT FOUND'
                            except Exception as e:
                                row['error'] = f'{error_text}; {e}'
                        repo_status.append(row)

                for row in repo_status:
                    updated[(row['name'], row['origin'], row['destination'])] = row
                    self.log(
                        f"{row['name']}: {row['status']} "
                        f"({row['origin']}={row.get('origin_commit')}, "
                        f"{row['destination']}={row.get('destination_commit')})"
                    )

                if sync and origin_client and destination_client:
                    group_results = sync_repos(
                        repo_status,
                        origin_client,
                        destination_client,
                        force=settings['force'],
                        log=self.log,
                    )
                    results.extend(group_results)
                    if group_results:
                        refreshed = check_repos_status(group, origin_client, destination_client)
                        for row in refreshed:
                            updated[(row['name'], row['origin'], row['destination'])] = row

            ordered = []
            for mapping in list_mappings():
                key = (mapping['name'], mapping['origin'], mapping['destination'])
                ordered.append(updated.get(key) or mapping_stub(mapping))

            self._set_state(
                repos=ordered,
                last_results=results,
                last_error='; '.join(errors) if errors else None,
            )
            self.log(f'Finished {action}')
        except Exception as e:
            self._set_state(last_error=str(e))
            self.log(f'Error during {action}: {e}')
            try:
                self._set_state(repos=[mapping_stub(item, status='ERROR') for item in list_mappings()])
            except Exception:
                pass
        finally:
            self._last_finished_ts = time()
            self._set_state(
                running=False,
                mode='idle',
                last_finished_at=_now_iso(),
            )

    @staticmethod
    def _iso_from_ts(timestamp: float) -> str:
        return datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec='seconds')


scheduler = SyncScheduler()
