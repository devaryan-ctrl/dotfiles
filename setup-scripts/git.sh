# Git identity switcher
gitid() {
  case "$1" in
  dev)
    git config user.name "dev"
    git config user.email "dev.aryan333@outlook.com"
    ;;
  aryan)
    git config user.name "Aryan Shinde"
    git config user.email "aryanpshinde2006@gmail.com"
    ;;
  show)
    git config user.name
    git config user.email
    return
    ;;
  list)
    echo "dev    — dev <dev.aryan333@outlook.com>"
    echo "aryan  — Aryan Shinde <aryanpshinde2006@gmail.com>"
    return
    ;;
  help | -h | --help | "")
    echo "Usage: gitid {dev|aryan|show|list}"
    return
    ;;
  *)
    echo "Unknown identity: $1" >&2
    return 1
    ;;
  esac

  if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "Error: Not inside a Git repository." >&2
    return 1
  fi

  echo "Git identity switched to: $1"
  git config user.name
  git config user.email
}
