# shellcheck shell=bash
# The functions that zsh and bash share: each shell reads this file.

# OMXTerm supports synchronized output, but its generic TERM identity cannot
# advertise that capability to tmux. Scope the hint to this client only.
tmux() {
  # Only the ordinary interactive entry points restore saved structure. Explicit
  # tmux commands/socket arguments used by scripts and agents stay native.
  if [[ -z "${TMUX:-}" ]]; then
    case "$#:${1:-}" in
      0:|1:a|1:attach|1:attach-session)
        "${HOME}/dotfiles/scripts/tmux-lazy" start
        return
        ;;
    esac
  fi

  if [[ -z "${TMUX:-}" && "${TERM_PROGRAM:-}" == "OMXTerm" ]]; then
    command tmux -T sync "$@"
    return
  fi

  command tmux "$@"
}


dtouch() {
  mkdir -p "$(dirname "$1")"
  touch "$1"
}

componentTs() {
  # code -r src/components/"$1"/index.tsx src/components/"$1"/"$1".tsx src/components/"$1"/"$1".module.css
  mkdir -p src/components/"$1"
  zed -a src/components/"$1"/index.tsx
  zed -a src/components/"$1"/"$1".spec.tsx
  zed -a src/components/"$1"/"$1".test.tsx
  zed -a src/components/"$1"/"$1".stories.tsx
  zed -a src/components/"$1"/"$1".module.css
}

componentJs() {
  code -r src/components/"$1"/styles.js src/components/"$1"/index.jsx src/components/"$1"/stories.jsx src/components/"$1"/"$1".spec.jsx
}

aula_c() {
  [ -z "$1" ] && echo "Empty Param, send a class name" && return
  ffmpeg -i \
    "${HOME}/Desktop/$1.mp4" -vf "scale=1920:1080" -sws_flags lanczos \
    -c:v libx264 -crf 23 -preset slow -c:a aac -b:a 160k \
    "${HOME}/Desktop/$1-c.mp4"
}

memoryUsage() {
  # shellcheck disable=SC2009
  ps -A -o rss,comm | grep -E "$1" | grep -v grep | awk '{ sum += $1 } END { printf "%.2f MB\n", sum / 1024 }'
}

deletePythonCache() {
    echo "Limpando diretórios de cache e build..."

    deactivate

    find . -type d \( -name "__pycache__" -o -name ".pytest_cache" -o -name ".tox" -o -name "*.egg-info" -o -name "build" -o -name "dist" \) -exec rm -r {} \;
    find . -type f \( -name "*.pyc" -o -name "*.pyo" \) -delete

    echo "Limpeza concluída com sucesso!"
}

ollama_stop_all() {
  ollama ps | awk 'NR>1 {print $1}' | xargs -L 1 ollama stop
}

ollama_update_models() {
  for model in $(ollama ls | tail +2 | cut -d ' ' -f 1); do
    loginfo "Pulling: ${model}"
    ollama pull "${model}"
  done
}

# Clear only this terminal: screen plus scrollback. ESC[3J also empties the
# current tmux pane's history; an untargeted `tmux clear-history` run outside
# a pane would wipe some other pane instead.
clear () {
  printf '\e[H\e[2J\e[3J'
}

convert_for_youtube() {
  local input="" output="" with_song=false
  local song="${HOME}/gdrive/BKP_EXTERNO_2/Edicao/youtube_library_music/lofi/todas-30db.mp3"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      -i|--input)  input="${2:?"$1 requires a value"}"; shift 2 ;;
      -o|--output) output="${2:?"$1 requires a value"}"; shift 2 ;;
      -s|--song)   with_song=true; shift ;;
      -h|--help)
        echo "Usage: convert_for_youtube -i <input> -o <output> [-s]"
        return 0 ;;
      *) echo "Unknown: $1" >&2; return 1 ;;
    esac
  done

  [[ -z "$input" ]]  && echo "Missing -i <input>" >&2  && return 1
  [[ -z "$output" ]] && echo "Missing -o <output>" >&2 && return 1
  [[ "$input" == "$output" ]] && echo "Input = output" >&2 && return 1

  local -a cmd=(
    ffmpeg -fflags +genpts+igndts
    -i "$input"
  )

  if $with_song; then
    cmd+=( -i "$song"
      -filter_complex "[0:a][1:a]amix=inputs=2:duration=first:normalize=0[a]"
      -map 0:v -map "[a]"
    )
  fi

  cmd+=(
    -c:v h264_videotoolbox -profile:v high -q:v 30
    -pix_fmt yuv420p
    -c:a aac -ar 48000 -b:a 192k
    -shortest -movflags +faststart
    "$output"
  )

  echo "${cmd[@]}"
  "${cmd[@]}"
}

backup_ssh() {
  if [[ -z "${HOST:-}" ]]; then
    HOST="$(hostname)"
  fi

  (
    ssh_dir="${HOME}/.ssh"
    output_dir="${HOME}/Desktop"
    output_file="${output_dir}/$(date "+%Y-%m-%d-%H-%M-%S-${HOST}").7z"

    [[ -z "${HOST:-}" ]] && logerror "No hostname found" && return 1
    [[ ! -d "${ssh_dir}" ]] && logerror "No .ssh directory found" && return 1

    if ! command -v 7z >/dev/null; then
      logerror "No 7zip not found"
      return 1
    fi

    echo
    cd "${HOME}" || return 1

    if 7z a -t7z -m0=lzma2 -mx=9 -mhe=on "${output_file}" "${ssh_dir}" -p; then

      loginfo "File saved to: ${output_file}"
      echo
      loginfo "Let's make sure the file and password is valid:"
      loginfo 7z x "${output_file}"
      echo

      loginfo "Use this command to extract: "

      if ! 7z t "${output_file}"; then
        rm -Rf "${output_file}"
        logerror "Try again."
        return 1
      fi

      echo

    else
      logerror "Command failed."
      rm -Rf "${output_file}"
    fi

    echo
  )
}

killgui() {
  if [[ "$(uname -s)" != "Linux" ]]; then
    echo "killgui: Linux only; skipped."
    return 0
  fi

  echo ">> Stopping graphical interface (sddm + wayland)..."
  sudo systemctl stop sddm
  sudo systemctl stop graphical.target
  echo ">> GUI stopped. SSH-only mode active."
}

startgui() {
  if [[ "$(uname -s)" != "Linux" ]]; then
    echo "startgui: Linux only; skipped."
    return 0
  fi

  echo ">> Starting graphical interface..."
  sudo systemctl start graphical.target
  sudo systemctl start sddm
}

# Wrapper para resolver um problema chato de SSH:
# Minha confusão se estou local ou no server
sshc() {
  if [ -z "${TMUX:-}" ]; then
    # Não estamos no tmux
    TERM=$SSH_TERM command ssh "$@"
    return
  fi

  # A subshell, so the traps that restore tmux are its own: in bash a function's
  # EXIT trap would be the whole shell's.
  (
    status_left=$(tmux show-options -gqv status-left)
    tmux setenv -g SSH_ACTIVE 1
    trap 'tmux setenv -g SSH_ACTIVE 0; tmux set -g status-left "$status_left"' EXIT
    trap 'exit 130' INT
    TERM=$SSH_TERM command ssh -q "$@"
  )
}
