# Dotfiles

Personal dev environment configuration. Managed with git; deployed via plain copies.

## Structure

```
.
├── nvim/            # Daily-driver Neovim config (full-stack web, lazy.nvim)
├── nvim-general/   # Isolated Python/general Neovim config (NVIM_APPNAME=nvim-general)
├── atuin/           # Atuin history config (non-default values only, documented inline)
├── starship.toml    # Starship prompt (nord palette, $fill two-line layout)
├── setup-scripts/   # Shell utilities (concat, git identity, repo-to-AI, node_modules cleaner, mason doctor)
├── .bashrc          # Stock Ubuntu skeleton (bash not the daily shell)
├── .zshrc           # Daily shell: zinit, mise, starship/zoxide/atuin, aliases
├── .tmux.conf       # Tmux configuration
└── .gitignore
```

## Prerequisites

* `git`
* `rsync` (used by the copy-based sync below)
* `mise` providing `neovim` 0.13.x and `python` 3.15 (LSP `basedpyright`/`ruff` and `debugpy` install through `mason` in `nvim-general`)

## Setup

```
git clone https://github.com/livipi702/dotfiles.git
cd dotfiles
cp .bashrc ~/.bashrc
cp .zshrc ~/.zshrc
cp .tmux.conf ~/.tmux.conf
cp starship.toml ~/.config/starship.toml
rsync -a --delete nvim/ ~/.config/nvim/
rsync -a --delete nvim-general/ ~/.config/nvim-general/
rsync -a atuin/ ~/.config/atuin/
source ~/.zshrc
```

Live files are plain copies, not symlinks. Edit in place, then sync back
before committing. The trailing slash on the source is required, and
`--delete` mirrors removals:

```
rsync -a --delete ~/.config/nvim/ nvim/
rsync -a --delete ~/.config/nvim-general/ nvim-general/
rsync -a ~/.config/atuin/ atuin/
cp ~/.config/starship.toml starship.toml
```

`atuin/` is synced without `--delete`: `config.toml` is the only file, and a future
atuin release may add its own alongside it.

Do not use `cp -r ~/.config/nvim nvim` here. `nvim/` already exists, so
`cp -r` copies *into* it and leaves a stray `nvim/nvim/`.

## nvim (daily driver)

Full-stack web config. Minimalist `lazy.nvim` setup: `init.lua` loads
`config/{options,diagnostics,lazy,keymaps,autocmds}`, one concern per file under `lua/plugins/`.
`lazy-lock.json` pins plugin versions. Treesitter highlight/folds run natively
through nvim 0.13 (native since 0.12); indentation uses `nvim-treesitter`'s experimental `indentexpr`
(its main branch is the parser manager). Lua styling is hand-maintained — no stylua.

```
nvim
```

## nvim-general (isolated Python/general)

Separate build; shares nothing with `nvim/` (own `share/state/cache`, own `lazy-lock.json`).
LSP via `basedpyright` + `ruff` (installed through `mason`, auto-enabled). Formatting is
`ruff_format` via `conform.nvim`. Debug via `debugpy` (`nvim-dap-python`). Tests via
`neotest-python` (`<leader>tf` file, `<leader>tn` nearest, `<leader>td` debug nearest).

```
NVIM_APPNAME=nvim-general nvim
alias vig='NVIM_APPNAME=nvim-general nvim'
```

First launch installs plugins (`lazy.nvim`) and tools (`mason`: `basedpyright`,
`ruff`, `debugpy`, `tree-sitter-cli`; node selection uses the native
(since 0.12) `an`/`in`/`]N`/`[N`, no treesitter-modules).

## setup-scripts

| Script            | Purpose                                                     |
| ----------------- | ----------------------------------------------------------- |
| `concat.sh`       | Directory merger (aliased as `concat`)                      |
| `git.sh`          | `gitid` — switch between git identities per repo            |
| `git2ai.py`       | Export a git repo as structured XML context for AI          |
| `clean-modules.sh`| Safely find and remove `node_modules` directories           |
| `mason-doctor.py` | Check/repair mason stores: broken tools, dead links, reinstalls |

## Shell

`.zshrc` is the daily shell: `zinit` plugins, `mise` activation, `EDITOR`/`VISUAL` set
to `nvim`, `eza`/`bat`/`btop`/`lazygit` aliases, `vig` alias, `starship`/`zoxide`/`atuin`
integrations, and `setup-scripts` aliases (`concat`, `git2ai`, `rm-modules`, `mason-doctor`, `git.sh`
sourcing). `MISE_GITHUB_TOKEN` is redacted here — export it in the local shell only.
`.bashrc` is the stock Ubuntu skeleton. `.tmux.conf` uses a portable login shell
(`$SHELL` with `sh` fallback) and pairs `vim-tmux-navigator` with both nvim configs.
