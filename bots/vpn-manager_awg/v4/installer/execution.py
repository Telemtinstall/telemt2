"""Resumable stage runner. Uncertain VPN changes need explicit server verification."""
from i18n import t
from progress import LABELS, run_process, safe_output
import subprocess

SAFE_RETRY = {'dependencies', 'packages', 'verification'}


class StageRunner:
    def __init__(self, state, env):
        self.state, self.env = state, env

    def run(self, name, command, protocol=False):
        data = self.state.data
        if name in data['done']:
            return
        previous = data.get('running')
        if previous and previous not in SAFE_RETRY:
            raise ValueError(t('Interrupted step: ') + previous + t('. Verify the server state first; automatic retry is forbidden. Use --resolve-stage after verification'))
        data['running'] = name
        self.state.save()
        self.current_stage = name
        try:
            if protocol:
                result = self._protocol(command)
                if name == 'hysteria2' and result == 78:
                    data.pop('running', None)
                    self.state.save()
                    raise ValueError(t('Hysteria release verification failed; protocol installation has not started. Retry after fixing the cause'))
                if result == 75:
                    data.pop('running', None)
                    self.state.save()
                    print(t('Restart required. Answers saved; run the resume command again.'))
                    raise SystemExit(75)
                if result:
                    raise ValueError(t('Step ') + name + t(' did not complete; verify the server state'))
            else:
                run_process(command, env=self.env, title=LABELS.get(name, name))
        except (RuntimeError, subprocess.SubprocessError, OSError):
            if name in SAFE_RETRY:
                data.pop('running', None)
                self.state.save()
            raise
        data['done'].append(name)
        data.pop('running', None)
        self.state.save()

    def _protocol(self, command):
        return run_process(command, env=self.env, check=False,
                           title=LABELS.get(self.current_stage, self.current_stage)).returncode
