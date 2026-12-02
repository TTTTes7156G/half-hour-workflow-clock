import json
import os
import re
from datetime import datetime, timedelta, timezone
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

UTC = timezone.utc
JST = timezone(timedelta(hours=9))
HALF_HOUR = timedelta(minutes=30)
MAX_RUNNER_WAIT = timedelta(minutes=30)
HOLD_MINUTES = {'overnight': 622, 'half-hour': 28, 'immediate': 0}
WORKFLOW_FILE = 'clock.yml'


def utc_text(moment):
    return moment.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def next_slot(moment):
    local = moment.astimezone(JST)
    first = local.replace(hour=8, minute=7, second=0, microsecond=0)
    last = first.replace(hour=21, minute=37)
    if local < first:
        return first.astimezone(UTC)
    if local >= last:
        return (first + timedelta(days=1)).astimezone(UTC)
    return (first + ((local - first) // HALF_HOUR + 1) * HALF_HOUR).astimezone(UTC)


def parse_slot(value):
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:00Z', value):
        raise ValueError('Invalid slot')
    slot = datetime.fromisoformat(value)
    if next_slot(slot - timedelta(seconds=1)) != slot:
        raise ValueError('Not a scheduled slot')
    return slot


def hold_for(now, due):
    return next(name for name, minutes in HOLD_MINUTES.items()
                if due - now >= timedelta(minutes=minutes))


def slot_start(due):
    return due - timedelta(minutes=7)


def slot_is_open(now, due):
    return due <= now < slot_start(due) + HALF_HOUR


class GitHubWorkflow:
    def __init__(self, address, token):
        if not isinstance(address, str) or not re.fullmatch(
                r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', address):
            raise ValueError('Missing workflow address')
        if not token:
            raise ValueError('Missing workflow token')
        owner, repo, workflow = address.split('/')
        self.endpoint = f'https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow}'
        self.headers = {
            'Accept': 'application/vnd.github+json',
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
            'User-Agent': 'half-hour-workflow-clock',
            'X-GitHub-Api-Version': '2026-03-10',
        }

    def request(self, path, body=None):
        data = json.dumps(body).encode('utf-8') if body is not None else None
        with urlopen(Request(self.endpoint + path, data=data, headers=self.headers), timeout=15) as response:
            result = response.read()
        return json.loads(result) if result else {}

    def recent_runs(self, since, **filters):
        query = urlencode({'branch': 'main', 'per_page': 50, 'created': '>=' + utc_text(since), **filters})
        return self.request('/runs?' + query)['workflow_runs']

    def dispatch(self, **inputs):
        self.request('/dispatches', {'ref': 'main', 'inputs': inputs})


def reserve(workflow, now, due, current_run_id):
    label = f'Clock {utc_text(due)}'
    for run in workflow.recent_runs(now - timedelta(days=1)):
        if run['id'] != current_run_id and run['display_title'] == label and run['status'] != 'completed':
            print(f'Already reserved {utc_text(due)}')
            return False
    hold = hold_for(now, due)
    workflow.dispatch(operation='tick', at=utc_text(due), hold=hold)
    print(f'Reserved {utc_text(due)} using {hold}')
    return True


def send_output(mode, due=None):
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as file:
        file.write(f'mode={mode}\n')
        if due is not None:
            file.write(f'at={utc_text(due)}\n')


def run_clock():
    operation = os.environ['CLOCK_OPERATION']
    if operation == 'verify':
        send_output('verify')
        return
    if operation != 'wait-test' and os.environ.get('CLOCK_ENABLED') != 'true':
        print('Clock is disabled.')
        return

    now = datetime.now(UTC)
    if operation == 'start' and os.environ['GITHUB_EVENT_NAME'] == 'schedule':
        if not 8 <= now.astimezone(JST).hour < 22:
            print('Outside the clock window.')
            return
    workflow = GitHubWorkflow(f'{os.environ["GITHUB_REPOSITORY"]}/{WORKFLOW_FILE}', os.environ['GITHUB_TOKEN'])
    if operation == 'wait-test':
        if os.environ['CLOCK_HOLD'] == 'half-hour':
            print('GitHub released the wait rule.')
        else:
            workflow.dispatch(operation='wait-test', hold='half-hour')
            print('A wait-rule test was reserved.')
        return
    run_id = int(os.environ['GITHUB_RUN_ID'])
    if operation == 'start':
        reserve(workflow, now, next_slot(now), run_id)
        return
    if operation != 'tick':
        raise ValueError('Unknown operation')

    due = parse_slot(os.environ['CLOCK_AT'])
    if due - now > MAX_RUNNER_WAIT:
        reserve(workflow, now, due, run_id)
        return
    sleep(max(0, (due - now).total_seconds()))
    now = datetime.now(UTC)
    # Reserve the successor before delivering, so a target error cannot stop the clock.
    reserve(workflow, now, next_slot(max(now, due)), run_id)
    if slot_is_open(now, due):
        send_output('run', due)
    else:
        print(f'Expired slot {utc_text(due)}')


def deliver():
    mode = os.environ['CLOCK_DELIVERY']
    if mode not in ('run', 'verify'):
        raise ValueError('Unknown delivery mode')
    due = parse_slot(os.environ['CLOCK_AT']) if mode == 'run' else None
    if due is not None and not slot_is_open(datetime.now(UTC), due):
        print('Slot closed before delivery.')
        return
    workflow = GitHubWorkflow(os.environ.get('CLOCK_TARGET'), os.environ.get('CLOCK_TARGET_TOKEN'))
    if due is not None:
        for run in workflow.recent_runs(slot_start(due), event='schedule'):
            if run['status'] != 'completed' or run['conclusion'] == 'success':
                print('The target already has a scheduled run in this slot.')
                return
    workflow.dispatch(mode=mode)
    print('The target accepted the signal.')


if __name__ == '__main__':
    try:
        if os.environ.get('CLOCK_DELIVERY'):
            deliver()
        else:
            run_clock()
    except HTTPError as error:
        raise SystemExit(f'GitHub API returned HTTP {error.code}.') from None
    except (OSError, ValueError, KeyError, TypeError):
        raise SystemExit('The clock could not complete. Check the configuration or GitHub connection.') from None
