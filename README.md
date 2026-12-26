# agent-handoff

Lets one AI agent publish a result as a web page that deletes itself, so that
another assistant can show it in a browser. You run it on storage of your own.

The case it was made for: you talk to the assistant in your car. It has a screen
with a browser, but not your data. A bot in the cloud has the data, but no screen.

```mermaid
sequenceDiagram
    participant You
    participant Car as Assistant in the car
    participant Bot as Bot in the cloud
    participant Web as Your storage
    You->>Car: "Ask my bot for today's report and show it"
    Car->>Bot: passes the request on
    Bot->>Bot: gets the data with its own CLI or MCP server
    Bot->>Web: uploads the page, valid for one hour
    Bot-->>Car: returns the address
    Car->>Web: opens it in the browser
    Note over Web: the page deletes itself
```

This is for data the assistant cannot reach itself. If it has a connector for your
service, you do not need a bot in between. A bot with a server of its own can
install whatever the service needs, such as a command line tool or a local MCP
server.

The credentials for the data stay with the bot. The receiving side needs nothing
but the address, so any assistant that can open a web page will do.

> **Status:** works with Grok in a Tesla and a Grok Bot. The expiry and the limits
> of the upload key are tested against a real Azure storage account.

## What is in here

- [skills/handoff](skills/handoff/SKILL.md): the skill, with the program inside
- [scripts/setup.sh](scripts/setup.sh): creates the Azure storage behind it
- [scripts/new-upload-key.sh](scripts/new-upload-key.sh): issues and revokes the
  upload key

```console
$ handoff.py put report.md
https://handoffab12cd34.z1.web.core.windows.net/h/5f0c9be1a7d24c3f8e6b1d90a4c7f2e2.html
$ handoff.py get https://handoffab12cd34.z1.web.core.windows.net/h/5f0c9be1a7d24c3f8e6b1d90a4c7f2e2.html
# Report for 24 December …
```

`put` turns Markdown into one self-contained page without scripts. The original
Markdown is embedded, and `get` returns exactly that. A finished `.html` file is
uploaded unchanged.

## Before you use it

**Everyone who has the address can read the page.** There is no login. The name
carries 128 random bits and the storage cannot be listed, so an address cannot be
guessed, but it can be forwarded, and every assistant that passes it on sees it.
Do not publish passwords, keys, or data that you may not disclose.

**The upload key** can only create new files. It cannot read, list, overwrite or
delete.

**Expiry:** every upload carries its own. The default is one hour. Pass
`--ttl` to keep a page longer, from one minute to seven days, for example
`--ttl 8h` or `--ttl 3d`. A lifecycle rule also deletes everything under
`h/` after seven days, in case another program uploads without an expiry.
An existing storage account picks up that rule when `make setup` is run
again.

## Set up the storage

Needs an Azure subscription, the
[Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), `jq`,
`openssl` and Python 3.

```bash
az login
make setup   # creates the storage, writes ~/.config/agent-handoff/config.json
```

It creates one resource group, `agent-handoff`, with one storage account in it, in
the subscription that `az account show` reports. The default region is
`germanywestcentral`; for another one, run `HANDOFF_LOCATION=eastus make setup`.
Running it again writes the current settings, including the clean-up rule,
and keeps the upload key.

The upload key is valid for a year. `make key` issues a new one and revokes all
earlier ones at once, so every agent then needs the new value.

To remove everything, including pages that have not expired yet:
`az group delete -n agent-handoff`.

### Why Azure

It accepts an expiry with each upload, to the millisecond, provided the account
has a hierarchical namespace. AWS S3 has none per file: its lifecycle rules count
in whole days.

## Give it to an agent

Every agent that publishes needs these environment variables. The first contains
the key: store it as a secret, not in the skill or a chat.

| Variable | Value |
| --- | --- |
| `HANDOFF_UPLOAD_URL` | `upload_url` from `config.json` |
| `HANDOFF_WEB_URL` | `web_url` from `config.json` |
| `HANDOFF_TIMEZONE` | optional, for the time on the page, such as `Europe/Berlin`; the default is UTC |

Its network must allow `*.blob.core.windows.net`.

**Grok Bot**: store the variables as secrets, then paste this into a chat with
the bot:

```text
Download https://raw.githubusercontent.com/hoppefamily/agent-handoff/main/skills/handoff/SKILL.md
with curl and save its content, unchanged, as a skill named handoff.
```

**Claude Code**: `make install-skill` links the skill into `~/.claude/skills`. On
the machine where you ran `make setup`, no variables are needed.

**Other agents**: copy the folder `skills/handoff` to where the agent looks for
skills.

The assistant in the car needs no installation. Ask it in one sentence, for
example: "Ask my bot for today's report as a page, and open the address it returns
in the browser."

In a Tesla, Grok can open web pages by voice. Not a Tesla App describes how, and
what the car needs for it:
[How to Use Grok to Load a Website and Read Articles in Your Tesla](https://www.notateslaapp.com/news/4745/how-to-use-grok-to-load-a-website-and-read-an-article-to-you).

## Development

```bash
make venv
make lint type test deadcode licenses
```

See [docs/ci-cd.md](docs/ci-cd.md) for what CI checks and
[CONTRIBUTING.md](CONTRIBUTING.md) for pull requests. Licence: Apache 2.0.
