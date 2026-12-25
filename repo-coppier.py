from progressbar import progressbar, Percentage, GranularBar, ETA, SimpleProgress
from tabulate import tabulate
from pprint import pprint
import argparse

from core import (
    SUPPORTED_SERVICES,
    add_repo,
    check_repos_status,
    create_clients,
    list_repos,
    resolve_repo_list,
    sync_repos,
)

PROGRESSBAR_SETTINGS = {
    'redirect_stdout': True,
    'widgets': [Percentage(), ' | (', SimpleProgress(), ') ', GranularBar(), ' ', ETA(), ]
}


def cli_progress(items):
    return progressbar(items, **PROGRESSBAR_SETTINGS)


def start_programm(args):
    if args.action == 'sync' or args.action == 'status':
        try:
            repos = resolve_repo_list(args.origin_service, args.repo, args.destination_service)
        except ValueError as e:
            print(e)
            return
        if not repos:
            print('No added repos found.')
            return

        o_client, d_client = create_clients(args.origin_service, args.destination_service)
        print('Checking commits...')
        repo_status = check_repos_status(repos, o_client, d_client, progress=cli_progress)
        if repo_status:
            print(tabulate(
                [[row['name'], row['origin_commit'], row['destination_commit'], row['status']] for row in repo_status],
                headers=['name', f'{o_client.service} commit', f'{d_client.service} commit', 'status'],
                tablefmt='mixed_grid',
            ))

        if args.action == 'sync':
            print('Syncing repos...')
            sync_repos(repo_status, o_client, d_client, args.force, progress=cli_progress)

    elif args.action == 'add':
        repo_name, created = add_repo(args.service[0], args.repo[0])
        if created:
            print(f'Repository {repo_name} added')
        else:
            print(f'Repository {repo_name} already in list')

    elif args.action == 'list':
        from core import list_mappings
        mappings = list_mappings(origin=args.service if args.service in SUPPORTED_SERVICES else None)
        pprint(mappings)

    elif args.action == 'serve':
        from web_app import run_server
        run_server(host=args.host, port=args.port)


def main():
    parser = argparse.ArgumentParser(prog='repo-copier.py',
                                     description='Tool copies your github repositories to gitlab')

    subparsers = parser.add_subparsers(dest='action', required=True,
                                       help='action to do: '
                                       'add - add new sync repository; '
                                       'sync - mirror repositories; '
                                       'list - list added repositories; '
                                       'status - show sync status; '
                                       'serve - start always-on web UI')

    parser_sync = subparsers.add_parser('sync')
    parser_sync.add_argument("--repo", "-r", type=str, required=False,
                             help='name')
    parser_sync.add_argument("--origin-service", "-os", type=str, required=False,
                             help='Origin repositories service', default='github',
                             choices=SUPPORTED_SERVICES)
    parser_sync.add_argument("--destination-service", "-ds", type=str, required=False,
                             help='Destination repositories service', default='gitlab',
                             choices=SUPPORTED_SERVICES)
    parser_sync.add_argument("--force", "-f", action=argparse.BooleanOptionalAction, default=False,
                             help='if mirror repo has changes enable force push on protected branches to push changes')

    parser_add = subparsers.add_parser('add')
    parser_add.add_argument("service", nargs=1,
                            type=str, help='repo service name',
                            choices=SUPPORTED_SERVICES)
    parser_add.add_argument("repo", nargs=1, type=str,
                            help='name')

    parser_list = subparsers.add_parser('list')
    parser_list.add_argument("service", nargs='?',
                             type=str,
                             help='repo service name',
                             choices=SUPPORTED_SERVICES)

    parser_status = subparsers.add_parser('status')
    parser_status.add_argument("--repo", "-r", type=str, required=False,
                               help='name')
    parser_status.add_argument("--origin-service", "-os", type=str, required=False,
                               help='Origin repositories service', default='github',
                               choices=SUPPORTED_SERVICES)
    parser_status.add_argument("--destination-service", "-ds", type=str, required=False,
                               help='Destination repositories service', default='gitlab',
                               choices=SUPPORTED_SERVICES)

    parser_serve = subparsers.add_parser('serve')
    parser_serve.add_argument('--host', default='0.0.0.0')
    parser_serve.add_argument('--port', type=int, default=9500)

    args = parser.parse_args()
    start_programm(args)


if __name__ == "__main__":
    main()
