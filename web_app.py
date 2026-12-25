from flask import Flask, jsonify, request, send_from_directory
from os.path import abspath, dirname, join

from config import save_tokens, tokens_status
from core import (
    add_repo,
    clear_username_cache,
    destination_repo_url,
    list_mappings,
    list_remote_repos,
    list_repos,
    mapping_stub,
    origin_repo_url,
    remove_repo,
)
from scheduler import scheduler
from settings import DEFAULT_SETTINGS, load_settings, save_settings

project_path = dirname(abspath(__file__))
static_path = join(project_path, 'static')

app = Flask(__name__, static_folder=static_path, static_url_path='/static')


def merged_repos() -> list[dict]:
    status_rows = {
        (row.get('name'), row.get('origin'), row.get('destination')): row
        for row in scheduler.snapshot().get('repos', [])
    }
    merged = []
    for mapping in list_mappings():
        key = (mapping['name'], mapping['origin'], mapping['destination'])
        row = dict(mapping_stub(mapping))
        row.update(status_rows.get(key) or {})
        row['name'] = mapping['name']
        row['origin'] = mapping['origin']
        row['destination'] = mapping['destination']
        row['origin_url'] = origin_repo_url(mapping)
        row['destination_url'] = destination_repo_url(mapping)
        merged.append(row)
    return merged


@app.get('/')
def index():
    return send_from_directory(static_path, 'index.html')


@app.get('/api/state')
def api_state():
    try:
        settings = load_settings()
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    snapshot = scheduler.snapshot()
    snapshot['repos'] = merged_repos()
    return jsonify({
        'settings': settings,
        'defaults': DEFAULT_SETTINGS,
        'repos_config': list_repos(),
        'mappings': list_mappings(),
        'tokens': tokens_status(),
        'scheduler': snapshot,
    })


@app.get('/api/settings')
def api_get_settings():
    try:
        return jsonify(load_settings())
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.put('/api/settings')
def api_put_settings():
    payload = request.get_json(silent=True) or {}
    try:
        current = load_settings()
        current.update(payload)
        saved = save_settings(current)
        scheduler.notify_settings_changed()
        return jsonify(saved)
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.put('/api/tokens')
def api_put_tokens():
    payload = request.get_json(silent=True) or {}
    try:
        status = save_tokens(payload)
        clear_username_cache()
        scheduler.log('API tokens updated')
        try:
            scheduler.request_status()
        except RuntimeError:
            pass
        return jsonify(status)
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.post('/api/repos/reload')
def api_reload_repos():
    try:
        mappings = scheduler.reload_repositories()
        return jsonify({
            'reloaded': True,
            'mappings': mappings,
            'repos_config': list_repos(),
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.get('/api/services/<service>/repos')
def api_service_repos(service):
    try:
        return jsonify({'service': service, 'repos': list_remote_repos(service)})
    except Exception as e:
        return jsonify({'error': str(e), 'repos': []}), 400


@app.post('/api/repos')
def api_add_repo():
    payload = request.get_json(silent=True) or {}
    origin = payload.get('origin') or payload.get('service') or 'github'
    destination = payload.get('destination') or ('gitlab' if origin == 'github' else 'github')
    name = payload.get('name') or payload.get('repo')
    try:
        repo_name, created = add_repo(origin, name, destination)
        scheduler.log(
            f'Repository {repo_name} ({origin} -> {destination}) '
            f'{"added" if created else "already in list"}'
        )
        try:
            scheduler.request_status()
        except RuntimeError:
            pass
        return jsonify({
            'name': repo_name,
            'created': created,
            'repos_config': list_repos(),
            'mappings': list_mappings(),
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.delete('/api/repos')
def api_delete_repo():
    payload = request.get_json(silent=True) or {}
    origin = payload.get('origin') or payload.get('service')
    destination = payload.get('destination')
    name = payload.get('name') or payload.get('repo')
    try:
        removed = remove_repo(origin, name, destination)
        if not removed:
            return jsonify({'error': f'Repository {name} not found'}), 404
        scheduler.log(f'Repository {name} ({origin} -> {destination}) removed')
        return jsonify({'removed': True, 'repos_config': list_repos(), 'mappings': list_mappings()})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.post('/api/sync')
def api_sync():
    payload = request.get_json(silent=True) or {}
    repo = None
    if payload.get('name') or payload.get('repo'):
        repo = {
            'name': payload.get('name') or payload.get('repo'),
            'origin': payload.get('origin'),
            'destination': payload.get('destination'),
        }
    try:
        scheduler.request_sync(repo)
        return jsonify({'started': True, 'scheduler': scheduler.snapshot()})
    except Exception as e:
        return jsonify({'error': str(e)}), 409


@app.post('/api/status')
def api_status():
    try:
        scheduler.request_status()
        return jsonify({'started': True, 'scheduler': scheduler.snapshot()})
    except Exception as e:
        return jsonify({'error': str(e)}), 409


def run_server(host='0.0.0.0', port=9500):
    load_settings()
    scheduler.start()
    try:
        from waitress import serve
        scheduler.log(f'Web UI listening on http://{host}:{port}')
        serve(app, host=host, port=port)
    except ImportError:
        scheduler.log(f'Web UI listening on http://{host}:{port}')
        app.run(host=host, port=port, debug=False, threaded=True)
