# shellcheck shell=bash
# shellcheck disable=SC2034 # read by the shell that loads this
# What Tab offers for our own commands, in zsh (zsh/config/completions) and in
# bash (bash/config/completions): "word[what it does]". The options use zsh's
# _arguments form; bash takes the word alone.

_om_words_sweep=(
  '(-n --dry-run)'{-n,--dry-run}'[only list what it would do]'
  '--reboot[also stop services and quit apps, right before a reboot]')
_om_words_synchosts=(
  '--skip-pull[no Git updates, only files]'
  '--sync-auth[also publish Pi logins from here]'
  '--additional-hosts[hosts that only receive]:host:_hosts')
_om_words_ff=(
  '(-q --quality)'{-q,--quality}'[1 to 100, higher = better and bigger]:quality (default 45)'
  '--copy[keep the video as it is, convert only the audio]'
  '--loudnorm[also even out the loudness]'
  '--subs[keep text subtitles]')
_om_words_norm=(
  '--target[loudness to reach]:LUFS (default -14)'
  '--peak[limiter ceiling]:dB (default -1.5)'
  '--max-gain[how far quiet passages may rise]:times (default 8)'
  '--no-leveler[only a fixed gain and the limiter, for music]')
_om_words_secret_proxy=(
  'doctor[check everything, with the fix for each problem]'
  'check[one real request with a key]' 'list[the keys, never their values]'
  'set[replace a value]' 'add[a new key]' 'remove[take a key out]'
  'log[what went through]' 'env[lines that opt a shell in]'
  'run[run a command opted in]' 'setup[first run]' 'help[everything]')
_om_words_sannux=(
  'run[the agent, in a throwaway container]' 'shell[a shell in the container]'
  'build[build the image]' 'rebuild[build it from scratch]'
  'up[start the long-running service]' 'stop[stop it, keeping its data]'
  'logs[follow a service]' 'ps[its containers]' 'templates[list the templates]')
_om_words_cred=(
  'list[stored names]' 'set[store a value]' 'rm[delete one]'
  'run[run a command with a secret]' 'setup[macOS helper, once]'
  'unit[systemd lines]')
_om_words_omq=(
  'ls[jobs, newest first]' 'logs[what a job printed]' 'show[one job]'
  'cancel[stop a job]' 'status[is the queue working]'
  'schedules[what runs later]' 'unschedule[remove a schedule]'
  'submit[queue a job]' 'schedule-add[queue it for later]')
# zsh's ((...)) form, which takes no brackets.
_om_words_homedns=(
  'on\:"Pi-hole, the normal way"' 'off\:"public DNS, while Pi-hole is down"')
_om_words_sudo_for=(
  '30m\:"30 minutes"' '2h\:"2 hours"' 'status\:"the current grant"'
  'revoke\:"end it now"')
