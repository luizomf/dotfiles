# shellcheck shell=bash
# The aliases that zsh and bash share: each shell reads this file.

# Misc
alias gitlog='git log --graph --pretty=format:"%Cred%h%Creset -%C(yellow)%d%Creset %s %Cgreen(%cr) %C(bold blue)<%an>%Creset" --abbrev-commit --all'
alias pipupgrade="pip freeze | sed -e 's/==.*//' | xargs pip install --upgrade"
alias pipdeleteall='pip freeze | xargs pip uninstall -y'

# Git
alias gitreset='git add . && git reset --hard'

# Kill
alias killcode='pkill -9 -f "Visual Studio Code"'
alias killchrome='pkill -9 -f "Google Chrome"'
alias killhelium='pkill -9 -f "^/Applications/Helium.app/"' # anchored: a loose "Helium" also hits editors and agents
alias killnode='pkill -9 -f node'
alias killpython='pkill -9 -f python'
alias killffmpeg='pkill -9 -f ffmpeg'
alias killchromecode='killcode ; killchrome'

# Linux
alias sudo='sudo ' # this is needed to use your aliases with sudo
alias s='sudo'     # this is needed to use your aliases with sudo

# Softwares
alias nano='nvim' # se vira

alias brewupdate='brew update ; brew upgrade ; omz update ; brew cleanup'
alias killadobe='sudo pkill -9 -f "Adobe" ; sudo pkill -9 -f "ACCFinderSync" ; sudo pkill -9 -f "CCXProcess.app" ; sudo pkill -9 -f "Core Sync.app" ; sudo pkill -9 -f "CCLibrary.app"'

# Mac OS
alias cleanmacos='sudo purge; sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder; sudo rm -rf ~/Library/Logs/*; osascript -e "tell app \"Finder\" to empty Trash" &> /dev/null'

# Private scripts, synced by synchosts; only where they exist.
[ -x ~/sannux-data/scripts/sweep ] && alias sweep='~/sannux-data/scripts/sweep'
[ -x ~/sannux-data/scripts/homedns ] && alias homedns='~/sannux-data/scripts/homedns'
alias brewcheck='brew leaves | sort'

# Tree ignorando .git, __pycache__, node_modules, .venv, dist, .DS_Store
alias tre="tree --prune -a -C -I '__pycache__|node_modules|.git|.venv|dist|.DS_Store|*.egg*|.pytest_cache|.ruff_cache'"
alias j="just"
alias sy='sofya'
