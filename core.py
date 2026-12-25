from datetime import datetime
from json import dump, load
from os.path import abspath, dirname, join
from threading import Lock

from git import GitCommandError, Repo, rmtree

from api_client import APIClient
from github import GithubClient
from gitlab import GitlabClient

SUPPORTED_SERVICES = {
    'github': GithubClient,
    'gitlab': GitlabClient,
}

project_path = dirname(abspath(__file__))
sync_list_path = join(project_path, 'repositories.json')
_repos_lock = Lock()


def load_repos() -> dict:
    with _repos_lock:
        try:
            with open(sync_list_path, 'r', encoding='utf-8') as repos_file:
                repositories = load(repos_file)
        except FileNotFoundError:
            return {}
        except ValueError:
            return {}
    if not isinstance(repositories, dict):
        return {}
    return repositories


def save_repos(data: dict) -> None:
    with _repos_lock:
        with open(sync_list_path, 'w', encoding='utf-8') as repos_file:
            dump(data, repos_file)
            repos_file.write('\n')


def normalize_repo_name(repo_name: str) -> str:
    name = (repo_name or '').strip()
    if not name:
        raise ValueError('Repository name is empty')
    if '/' in name:
        name = name.rstrip('/').split('/')[-1]
    if name.endswith('.git'):
        name = name[:-4]
    if not name:
        raise ValueError('Unsupported repository name')
    return name


def default_destination(origin: str) -> str:
    return 'gitlab' if origin == 'github' else 'github'


def _mapping_key(mapping: dict) -> tuple[str, str, str]:
    return mapping['name'], mapping['origin'], mapping['destination']


def normalize_mapping(raw: dict) -> dict:
    name = normalize_repo_name(raw.get('name') or raw.get('repo') or '')
    origin = raw.get('origin') or raw.get('origin_service') or raw.get('service')
    destination = raw.get('destination') or raw.get('destination_service') or default_destination(origin)
    if origin not in SUPPORTED_SERVICES:
        raise ValueError(f'Unsupported origin service: {origin}')
    if destination not in SUPPORTED_SERVICES:
        raise ValueError(f'Unsupported destination service: {destination}')
    if origin == destination:
        raise ValueError('Origin and destination must be different')
    return {'name': name, 'origin': origin, 'destination': destination}


def load_mappings() -> list[dict]:
    raw = load_repos()
    mappings = []
    seen = set()

    stored = raw.get('repositories')
    if isinstance(stored, list):
        for item in stored:
            if not isinstance(item, dict):
                continue
            mapping = normalize_mapping(item)
            key = _mapping_key(mapping)
            if key not in seen:
                mappings.append(mapping)
                seen.add(key)
        return mappings

    for service, names in raw.items():
        if service not in SUPPORTED_SERVICES or not isinstance(names, list):
            continue
        for name in names:
            mapping = normalize_mapping({
                'name': name,
                'origin': service,
                'destination': default_destination(service),
            })
            key = _mapping_key(mapping)
            if key not in seen:
                mappings.append(mapping)
                seen.add(key)
    return mappings


def save_mappings(mappings: list[dict]) -> None:
    save_repos({'repositories': [normalize_mapping(item) for item in mappings]})


def add_repo(service: str, repo_name: str, destination: str | None = None) -> tuple[str, bool]:
    mapping = normalize_mapping({
        'name': repo_name,
        'origin': service,
        'destination': destination or default_destination(service),
    })
    mappings = load_mappings()
    if any(_mapping_key(item) == _mapping_key(mapping) for item in mappings):
        return mapping['name'], False
    mappings.append(mapping)
    save_mappings(mappings)
    return mapping['name'], True


def remove_repo(service: str, repo_name: str, destination: str | None = None) -> bool:
    repo_name = normalize_repo_name(repo_name)
    destination = destination or default_destination(service)
    mappings = load_mappings()
    kept = [
        item for item in mappings
        if not (item['name'] == repo_name and item['origin'] == service and item['destination'] == destination)
    ]
    if len(kept) == len(mappings):
        return False
    save_mappings(kept)
    return True


def list_repos(service: str | None = None) -> dict:
    grouped = {name: [] for name in SUPPORTED_SERVICES}
    for mapping in load_mappings():
        grouped.setdefault(mapping['origin'], []).append(mapping['name'])
    if service:
        return {service: grouped.get(service, [])}
    return grouped


def list_mappings(origin: str | None = None, destination: str | None = None,
                  repo_name: str | None = None) -> list[dict]:
    mappings = load_mappings()
    if origin:
        mappings = [item for item in mappings if item['origin'] == origin]
    if destination:
        mappings = [item for item in mappings if item['destination'] == destination]
    if repo_name:
        repo_name = normalize_repo_name(repo_name)
        mappings = [item for item in mappings if item['name'] == repo_name]
    return mappings


_username_cache: dict[str, str] = {}
SERVICE_DOMAINS = {
    'github': 'github.com',
    'gitlab': 'gitlab.com',
}


def list_remote_repos(service: str) -> list[str]:
    if service not in SUPPORTED_SERVICES:
        raise ValueError(f'Unsupported service: {service}')
    client = SUPPORTED_SERVICES[service]()
    _username_cache[service] = client.user_name
    return sorted(client.projects_id)


def get_service_username(service: str) -> str | None:
    if service in _username_cache:
        return _username_cache[service]
    try:
        client = create_client(service)
    except Exception:
        return None
    _username_cache[service] = client.user_name
    return client.user_name


def origin_repo_url(mapping: dict) -> str | None:
    return service_repo_url(mapping['origin'], mapping['name'])


def destination_repo_url(mapping: dict) -> str | None:
    return service_repo_url(mapping['destination'], mapping['name'])


def service_repo_url(service: str, repo_name: str) -> str | None:
    username = get_service_username(service)
    domain = SERVICE_DOMAINS.get(service)
    if not username or not domain:
        return None
    return f'https://{domain}/{username}/{repo_name}'


def clear_username_cache() -> None:
    _username_cache.clear()


def create_client(service: str) -> APIClient:
    if service not in SUPPORTED_SERVICES:
        raise ValueError(f'Unsupported service: {service}')
    client = SUPPORTED_SERVICES[service]()
    _username_cache[service] = client.user_name
    return client


def create_clients(origin_service: str, destination_service: str) -> tuple[APIClient, APIClient]:
    return create_client(origin_service), create_client(destination_service)


def _serialize_date(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def mapping_stub(mapping: dict, status: str = 'PENDING') -> dict:
    return {
        'name': mapping['name'],
        'origin': mapping['origin'],
        'destination': mapping['destination'],
        'origin_commit': None,
        'destination_commit': None,
        'status': status,
    }


def check_repos_status(repo_list: list, o_client: APIClient, d_client: APIClient, progress=None) -> list[dict]:
    repo_status = []
    iterator = progress(repo_list) if progress else repo_list
    for repo in iterator:
        mapping = repo if isinstance(repo, dict) else {
            'name': repo,
            'origin': o_client.service,
            'destination': d_client.service,
        }
        repo_data = mapping_stub(mapping)
        try:
            o_date = o_client.get_last_commit_date(mapping['name'])
            d_date = d_client.get_last_commit_date(mapping['name'])
        except Exception as e:
            repo_data['status'] = 'ERROR'
            repo_data['error'] = str(e)
            repo_status.append(repo_data)
            continue

        repo_data['origin_commit'] = _serialize_date(o_date) or 'NOT FOUND'
        repo_data['destination_commit'] = _serialize_date(d_date) or 'NOT FOUND'
        repo_data[f'{o_client.service} commit'] = repo_data['origin_commit']
        repo_data[f'{d_client.service} commit'] = repo_data['destination_commit']

        if not o_date:
            repo_data['status'] = 'SKIP'
        elif not d_date and mapping['name'] not in d_client.projects_id:
            repo_data['status'] = 'CREATE'
        else:
            repo_data['status'] = 'UPDATE'
            if d_date and o_date <= d_date:
                repo_data['status'] = 'LATEST'

        repo_status.append(repo_data)
    return repo_status


def sync_repos(repo_status: list[dict], o_client: APIClient, d_client: APIClient,
               force=False, progress=None, log=print) -> list[dict]:
    results = []
    pending = [repo for repo in repo_status if repo['status'] not in ('LATEST', 'SKIP')]
    if not pending:
        log('All repos are up to date.')
        return results

    iterator = progress(pending) if progress else pending
    for repo_data in iterator:
        result = {
            'name': repo_data['name'],
            'status': repo_data['status'],
            'ok': False,
            'message': '',
        }
        repo_path = join(project_path, 'cloned_repos', repo_data['name'])
        repo = None
        try:
            if repo_data['status'] == 'CREATE':
                origin_link = o_client.get_project_link(repo_data['name'])
                url = d_client.create_project(repo_data['name'], origin_link)
                if url:
                    log(f'New repo created on service {d_client.service}. Link: {url}')

            repo = Repo.clone_from(o_client.get_token_repo_url(repo_data['name']), repo_path, bare=True)
            try:
                d_remote = repo.create_remote('mirror', d_client.get_token_repo_url(repo_data['name']))
            except Exception:
                d_remote = repo.create_remote('awdadad123', d_client.get_token_repo_url(repo_data['name']))

            try:
                d_remote.push(mirror=True).raise_if_error()
                result['ok'] = True
                result['message'] = 'synced'
                log(f"Repository {repo_data['name']} synced")
            except GitCommandError as e:
                if force:
                    log(f'Exception occured while pushing repo. Trying to force push repo. Info:\n{e}')
                    d_remote.push(mirror=True, force=True,
                                  allow_unsafe_options=True, force_with_lease=True).raise_if_error()
                    result['ok'] = True
                    result['message'] = 'force synced'
                    log(f"Repository {repo_data['name']} force synced")
                else:
                    result['message'] = str(e)
                    log(f'Exception occured while pushing repo. Enable force pushing (--force) might help. Info:\n{e}')
        except Exception as e:
            result['message'] = str(e)
            log(f"Exception occured while syncing {repo_data['name']}. Info:\n{e}")
        finally:
            if repo is not None:
                repo.close()
            try:
                rmtree(repo_path)
            except Exception:
                pass
        results.append(result)
    return results


def resolve_repo_list(origin_service: str, repo_name: str | None = None,
                     destination_service: str | None = None) -> list[dict]:
    mappings = list_mappings(origin=origin_service, destination=destination_service, repo_name=repo_name)
    if repo_name and not mappings:
        raise ValueError(f"repo {repo_name} not in repos list. Use 'list' action to check added repositories.")
    return mappings
