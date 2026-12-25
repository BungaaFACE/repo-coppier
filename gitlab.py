from config import get_gitlab_token
from api_client import APIClient
from datetime import datetime


class GitlabClient(APIClient):
    def __init__(self):
        self.domain = 'gitlab.com'
        self.api_url = 'https://gitlab.com/api/v4'
        super().__init__(token=get_gitlab_token())

    @property
    def service(self):
        return 'gitlab'

    def _get_user(self):
        user = self._get(url=f'{self.api_url}/user')
        return user['username'], user['id']

    def _get_projects(self):
        projects = {}
        page = 1
        while True:
            batch = self._get(
                url=f'{self.api_url}/users/{self.user_name}/projects',
                params={'per_page': 100, 'page': page}
            )
            if not batch:
                break
            projects.update({project['name']: project['id'] for project in batch})
            if len(batch) < 100:
                break
            page += 1
        return projects

    def get_last_commit_date(self, repo):
        if repo in self.projects_id:
            commits = self._get(
                url=f'{self.api_url}/projects/{self.projects_id[repo]}/repository/commits',
                params={'per_page': 1}
            )
            if commits:
                date_str = commits[0]['committed_date']
                date = datetime.strptime(date_str, '%Y-%m-%dT%H:%M:%S.%f%z')
                date = date.astimezone()
                return date

    def get_project_link(self, project_name):
        return super().get_project_link(project_name)

    def get_token_repo_url(self, project_name) -> str:
        return super().get_token_repo_url(project_name)

    def create_project(self, project_name, project_link):
        if project_name not in self.projects_id:
            response = self._post(
                url=f'{self.api_url}/projects',
                json={
                    'name': project_name,
                    'description': f'Mirror of {project_link}'
                }
            )
            self.projects_id[project_name] = response['id']
            return response['web_url']

    def enable_force_push(self, project_name):
        prot_branches: list = self._get(
            url=f'{self.api_url}/projects/{self.projects_id[project_name]}/protected_branches',
            params={'allow_force_push': False}
        )
        no_fpush = filter(lambda branch: not branch['allow_force_push'], prot_branches)
        for branch in no_fpush:
            response = self._patch(
                url=f'{self.api_url}/projects/{self.projects_id[project_name]}/protected_branches/{branch["name"]}',
                json={'allow_force_push': True}
            )


if __name__ == "__main__":
    from pprint import pprint
    gitlab = GitlabClient()
    print(gitlab.user_id)
    print(gitlab.user_name)
    # print(gitlab.get_last_commit_date('test_project'))
    # gitlab.create_project('test_project3', 'test_origin_project_link.com')
    gitlab.enable_force_push('repo-coppier')
