"""Whether an operation asks the user first, and a short label saying why.

`mark(document)` reads an operation's method, path and words and answers
`(hitl, label)`. The label is what the operation does, in a few words, as
`deletes a user` or `lists files`: a change asks first, a read does not. The
method alone misleads often enough (a POST that only searches, a GET that
reveals a secret), so the words decide before the method does. A package's
own `hitl` table in services.yaml overrides any answer here, operation by
operation.
"""

import json
import re

#: Verbs that only look something up. A POST that starts with one, and names no change, is a read.
READS = {
    "get", "list", "search", "query", "retrieve", "fetch", "find", "lookup", "look", "check", "validate",
    "preview", "estimate", "calculate", "compute", "count", "describe", "read", "view", "show", "compare",
    "return", "inspect", "autocomplete", "suggest", "batchget", "translate", "detect", "analyze",
    "analyse", "explain", "summarize", "summarise", "tokenize", "embed", "classify", "moderate", "match",
    "filter", "aggregate", "download", "introspect", "dry-run", "geocode", "route",
    "screen", "score", "rank", "rerank", "evaluate", "lint", "parse", "render", "diff",
    "browse", "discover", "identify", "locate", "predict", "recommend", "verify-only",
}
#: Verbs that change something. One anywhere in a POST's opening words makes it a change.
WRITES = {
    "create", "add", "update", "delete", "remove", "send", "post", "put", "patch", "set", "replace", "cancel",
    "revoke", "approve", "reject", "merge", "invite", "transfer", "refund", "capture", "pay", "charge",
    "publish", "start", "stop", "run", "trigger", "upload", "import", "archive", "restore", "rotate", "reset",
    "enable", "disable", "assign", "attach", "detach", "link", "unlink", "subscribe", "unsubscribe", "move",
    "copy", "rename", "close", "open", "reopen", "lock", "unlock", "ban", "kick", "block", "follow", "mute",
    "pin", "star", "accept", "decline", "submit", "confirm", "void", "finalize", "register", "deploy",
    "rollback", "restart", "reboot", "pause", "resume", "terminate", "purge", "clear", "book", "order",
    "purchase", "buy", "sell", "write", "insert", "modify", "edit", "change", "mark", "apply", "execute",
    "launch", "schedule", "issue", "redeem", "withdraw", "deposit", "dispatch", "generate", "fork", "sync",
    "grant", "share", "unshare", "complete", "dismiss", "react", "vote", "like", "join", "leave", "install",
    "uninstall", "provision", "release", "tag", "commit", "push", "convert", "clone", "duplicate", "sign",
    "verify", "initiate", "retry", "activate", "deactivate", "upsert", "hide", "unhide", "save", "unarchive",
    "associate", "disassociate", "refresh", "resend", "prepare", "invalidate", "claim", "append", "acknowledge",
    "reply", "regenerate", "promote", "demote", "invoke", "ingest", "authorize", "request", "record", "receive",
    "protect", "unprotect", "transform", "roll", "make", "manage", "stream", "log", "track", "notify", "test",
    "destroy", "expire", "suspend", "unsuspend", "escalate", "snooze", "reassign", "exchange", "reverse",
    "settle", "dispute", "fulfill", "ship", "return-item", "checkout", "reserve", "top", "fund", "bill",
    "enroll", "unenroll", "onboard", "offboard", "hire", "fire", "rate", "comment", "message", "call", "dial",
    "email", "text", "broadcast", "ping", "wake", "sleep", "scale", "resize", "migrate", "upgrade", "downgrade",
    "backup", "snapshot", "failover", "drain", "cordon", "evict", "kill", "abort", "skip", "rerun", "requeue",
    "unassign", "unpin", "unstar", "unfollow", "unmute", "unblock", "unban", "unpublish", "unlike", "untag",
    "turn", "toggle", "switch", "flag", "unflag", "report", "redact", "anonymize", "erase", "wipe",
    "export", "simulate", "resolve", "unresolve", "scan",
    "provide", "acquire", "abdicate", "strike", "prevent", "unsnooze", "perform", "warn", "deregister", "use", "review", "connect", "disconnect", "force", "handle", "ask",
    "initialize", "process", "redeliver", "rerequest", "watch", "store", "revise", "decide", "extend", "revert",
    "re-run", "replay", "renew", "squash", "unregister", "operate", "respond", "assemble", "reorder",
    "instantiate", "extract", "remember", "undismiss", "crawl", "mint", "configure", "unrevoke", "propose",
    "begin", "signal", "compose", "relate", "repair", "reactivate", "index", "deny", "mutate", "overwrite",
    "map", "reprioritize", "re-prioritize", "select", "triage", "override", "rollout", "recalculate", "end",
    "stage", "plan", "enqueue", "dequeue", "queue", "finish", "bind", "unbind", "pair", "unpair", "rebuild",
    "redeploy", "reindex", "reprocess", "resubmit", "recreate", "reschedule", "reconnect", "reauthorize",
    "elevate", "impersonate", "quarantine", "whitelist", "blacklist", "allow", "pull", "fetch-and-store",
}
#: Changes plain enough that one among a read's opening words makes it a change (`get or create`).
CORE = {"create", "add", "update", "delete", "remove", "send", "set", "replace", "cancel", "revoke", "save",
        "write", "insert", "modify", "start", "trigger", "generate", "upload", "import", "upsert"}
#: What a GET has to say it does before it asks first; a GET that `runs a query` is still a read.
GET_ACTS = {"create", "update", "delete", "remove", "send", "revoke", "cancel", "trigger", "start", "stop",
            "restart", "reboot", "approve", "reject", "activate", "deactivate", "close", "terminate", "purge"}
#: Verbs that are as often the thing itself: `Comments list`, `Email routing`, `Billing history`.
NOUNY = {"bill", "comment", "email", "text", "message", "call", "log", "flag", "exchange", "invite", "report",
         "rate", "order", "release", "tag", "link", "star", "pin", "issue", "schedule", "record", "request",
         "snapshot", "backup", "stream", "track", "test", "ping", "share", "filter", "route", "score", "rank",
         "view", "match", "count", "fund", "top", "fire", "switch", "review", "store", "plan", "index", "queue", "map", "signal", "stage", "pair", "end", "force", "watch", "process", "scale", "roll", "block",
         "lock", "transfer", "refund", "deposit", "charge", "vote", "like", "fork", "commit", "push", "purchase",
         "reply", "dispute", "claim", "change", "mark", "post", "patch", "grant", "sign", "move", "open", "close"}
#: A POST whose path ends in one of these, and whose words name no verb, is a lookup.
ASKING = {"search", "query", "list", "get", "lookup", "find", "details", "count", "validate", "preview", "check",
          "estimate", "batchget", "batch-get", "read", "info"}
DETERMINERS = {"a", "an", "the", "all", "my", "your", "one", "multiple", "new", "existing", "this", "that", "any", "each", "every", "some"}
AFTER_NOUN = {"to", "-", "list", "details", "history", "settings", "routing", "usage", "search", "of", "for", "in", "and", "by", "info"}
#: A read that hands back something secret asks first all the same.
SECRET = re.compile(r"\b(reveal|decrypt|unmask|private key|secret value|recovery codes?|backup codes?|plaintext)\b", re.I)
#: A GET whose path is an action, not a thing.
ACTING = re.compile(r"/(logout|signout|revoke|unsubscribe|delete|destroy|send|trigger|execute|start|stop|restart|reboot|shutdown)/?$", re.I)
VERB = {"GET": "reads", "HEAD": "checks", "OPTIONS": "checks", "POST": "creates", "PUT": "replaces", "PATCH": "updates", "DELETE": "deletes"}
IRREGULAR = {"is": "is", "has": "has", "do": "does", "go": "goes"}
LIMIT = 90


def third_person(verb):
    """A verb as the label says it: `create` to `creates`, `apply` to `applies`, `search` to `searches`."""
    low = verb.lower()
    if low in IRREGULAR:
        return IRREGULAR[low]
    if low.endswith(("s", "x", "z", "ch", "sh", "o")):
        return low + "es"
    if low.endswith("y") and len(low) > 2 and low[-2] not in "aeiou":
        return low[:-1] + "ies"
    return low + "s"


def stem(word):
    """The plain verb behind a word as specs write it: `Lists`, `Creating`, `Deleted` and `list` alike."""
    low = re.sub(r"[^a-z-]", "", word.lower())
    if low in READS or low in WRITES:
        return low
    for ending, back in (("ies", "y"), ("es", ""), ("s", ""), ("ing", ""), ("ing", "e"), ("ed", ""), ("d", "")):
        if low.endswith(ending):
            base = low[: -len(ending)] + back
            if base in READS or base in WRITES:
                return base
    return low


#: Words a summary may open with that only qualify the verb after them.
QUALIFIERS = {"bulk", "batch", "quick", "temporarily", "manually", "force", "forcibly", "permanently", "partially", "partial", "async", "asynchronously"}
MARKERS = re.compile(r"^\s*(\((deprecated|beta|alpha|preview|legacy)\)|\[(deprecated|beta|alpha|preview|legacy)\])\s*[:\-]?\s*", re.I)
#: The last word of a machine-made operation name, as the verb it stands for.
LEADS = {"get", "list", "create", "update", "delete", "retrieve", "search", "add", "remove", "set", "post",
         "put", "patch", "find", "fetch", "send", "upload", "cancel", "bulk", "batch"}
TAILS = {"list": "list", "create": "create", "retrieve": "get", "read": "get", "get": "get", "update": "update",
         "destroy": "delete", "delete": "delete", "remove": "delete", "search": "search", "patch": "update"}


def is_verb(head, rest):
    """Whether a line's first word is the verb of it, and not a thing that only looks like one."""
    low, base = re.sub(r"[^a-z-]", "", head.lower()), stem(head)
    if base not in READS and base not in WRITES:
        return False
    if low != base and low.endswith(("ing", "ed")):
        return False
    if base in NOUNY:
        following = rest.split(" ", 1)[0].lower() if rest else ""
        if following in AFTER_NOUN or (low != base and following not in DETERMINERS):
            return False
    return True


def plain(line):
    """A Title Case line in ordinary case; acronyms and mixed-case names keep theirs."""
    words = line.split()
    long = [w for w in words[1:] if len(w) > 3]
    if len(long) < 2 or sum(1 for w in long if w[0].isupper() and w[1:].islower()) < 0.6 * len(long):
        return line
    return " ".join(w.lower() if w[:1].isupper() and w[1:].islower() else w for w in words)


def first_line(text):
    text = re.sub(r"<[^>]+>|[`*_#]", "", str(text or ""))
    text = " ".join(text.split())
    text = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return text.rstrip(".!:; ")


def split_id(operation_id):
    """An operationId as words: `listUserRepos`, `repos/list-for-user` and `users.messages.list` alike."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(operation_id or ""))
    return " ".join(part for part in re.split(r"[^A-Za-z0-9]+", spaced) if part).lower()


def named(operation_id):
    """A machine-made operation name as a phrase that opens with its verb.

    `environments_dashboards_partial_update` reads `update environments dashboards`: such names
    put the verb last, and `partial update` and `destroy` are an update and a delete."""
    words = split_id(operation_id).split()
    if not words:
        return ""
    if words[0] in LEADS:
        return " ".join(words)
    if words[-1] in TAILS:
        body = words[:-1]
        if body and body[-1] == "partial":
            body = body[:-1]
        return " ".join([TAILS[words[-1]], *body])
    return " ".join(words)


def noun(path):
    """What a path is about, when the spec gave the operation no words: its last fixed segment."""
    parts = [p for p in path.split("/") if p and not p.startswith("{")]
    last = re.sub(r"[_\-.:]+", " ", parts[-1]) if parts else "the resource"
    one = path.rstrip("/").endswith("}")
    if one and last.endswith("ies"):
        last = last[:-3] + "y"
    elif one and last.endswith("s") and not last.endswith("ss"):
        last = last[:-1]
    article = "an" if last[:1] in "aeiou" else "a"
    return f"{article} {last}" if one else last


def clip(text):
    text = re.sub(r"\b(\w+)( \1\b)+", r"\1", text.strip())  # `team team groups` says `team` once
    return text if len(text) <= LIMIT else text[: LIMIT - 1].rsplit(" ", 1)[0] + "…"


def phrase(method, path, summary, operation_id=""):
    """The label and the verb it opens with: the summary in the third person, else method and path."""
    line = MARKERS.sub("", first_line(summary))
    old = ""
    if line.lower().startswith("deprecated"):
        line, old = "", " (deprecated)"
    if line and " " not in line and re.search(r"[a-z][A-Z]|_", line):
        line = named(line)
    line = plain(line or named(operation_id))
    if not line:
        return f"{VERB.get(method, 'calls')} {noun(path)}{old}", ""
    head, _, rest = line.partition(" ")
    rest += old
    qualifier = ""
    if head.lower() in QUALIFIERS and rest and is_verb(*rest.partition(" ")[::2]):
        qualifier, (head, _, rest) = head.lower() + " ", rest.partition(" ")
        qualifier = "" if qualifier.strip() in ("partially", "partial") else qualifier
    if "/" in head and is_verb(head.split("/")[0], rest):
        first, second = head.split("/", 1)
        if stem(second) in READS or stem(second) in WRITES:
            head, rest = first, f"or {third_person(stem(second))} {rest}".strip()
    if re.fullmatch(r"[A-Z][a-z]+(?:[A-Z][a-z]+)+", head) and is_verb(*named(head).partition(" ")[::2]):
        head, _, more = named(head).partition(" ")
        rest = f"{more} {rest}".strip()
    base = stem(head)
    verbal = is_verb(head, rest)
    if verbal and base == "check" and rest.split(" ", 1)[0].lower() in ("in", "out"):
        return clip(f"checks {rest}"), "checkin"
    if not verbal and re.fullmatch(r"[A-Za-z-]{3,}", head) and rest.split(" ", 1)[0].lower() in DETERMINERS:
        # an unlisted word followed by `a` or `the` is the line's verb: `Reorder a field`, `Disconnects an app`
        low = head.lower()
        said = low if low.endswith("s") and not low.endswith("ss") else third_person(low)
        rest = rest[:1].lower() + rest[1:] if not rest[:2].isupper() else rest
        return clip(f"{said} {rest}"), "other"
    if qualifier and verbal:
        rest = f"{rest} ({qualifier.strip()})" if rest else qualifier.strip()
    if verbal:
        rest = rest[:1].lower() + rest[1:] if rest[:2] and not rest[:2].isupper() else rest
        return clip(f"{third_person(base)} {rest}".strip()), base
    line = f"{qualifier}{head} {rest}".strip()
    lowered = line[:1].lower() + line[1:] if not line[:2].isupper() else line
    return clip(f"{VERB.get(method, 'calls')} {lowered}"), ""


def mark(document, operation_id="", lean="write"):
    """`(hitl, label)` for one service document.

    `lean` is what a POST with no verb to go by is taken for: a `write`, or, for an API that
    reads by POST throughout, a `read`."""
    method, _, path = document["key"].partition(" ")
    content = json.loads(document["content"])
    summary, description = content.get("summary", ""), content.get("description", "")
    said, borrowed = summary, not summary
    if not said:
        # with no summary, the description's opening sentence when it opens with a verb, else the operation's name
        opening_line = MARKERS.sub("", first_line(description))
        if len(opening_line.split()) > 1 and not opening_line.split()[0].endswith(",") and is_verb(*opening_line.partition(" ")[::2]):
            said = opening_line
        elif not named(operation_id):
            said = opening_line
    label, verb = phrase(method, path, said, operation_id)
    said_words = [re.sub(r"[^a-z-]", "", w.lower()) for w in (first_line(said) or named(operation_id)).split()[:14]]
    # a change among a read's opening words counts when it is said as a verb: `get or create`, not `list updates`
    opening = {stem(w) for i, w in enumerate(said_words) if i and said_words[i - 1] in ("or", "and", "then", "and/or")}
    label = re.sub(r"^(\S+ (?:or|and) )(\w+)(?= )", lambda m: m[1] + (third_person(m[2]) if m[2] in READS | WRITES else m[2]), label)
    if method in ("GET", "HEAD", "OPTIONS"):
        if SECRET.search(f"{summary} {first_line(description)}"):
            return True, clip(f"reveals a secret: {label}")
        if verb == "generate" and re.search(r"\b(jwt|token)\b", label, re.I):
            return True, clip(f"reveals a secret: {label}")
        # a verb taken from a description is not enough to make a GET ask
        return bool((ACTING.search(path) and verb not in READS) or (verb in GET_ACTS and not borrowed)), label
    if method == "DELETE":
        return True, label if verb else clip(f"deletes {noun(path)}" if not first_line(summary) else label)
    last = re.sub(r"\.\w+$", "", re.sub(r"^.*[/:]", "", path.rstrip("/"))).lower()
    if method == "POST" and last in ("delete", "remove", "destroy", "cancel", "revoke"):
        return True, label if verb in WRITES else clip(f"{third_person(last)} {noun(path.rsplit('/', 1)[0] + '/{id}')}")
    if method == "POST" and verb in READS and not (opening & WRITES):
        return False, label
    if method == "POST" and not verb:
        last = re.sub(r"^.*[/:]", "", path.rstrip("/")).lower()
        if re.fullmatch(r"continue(_v\d+)?|\w+_continue", last):
            return False, clip("gets the next page: " + label.removeprefix("creates "))
        if lean == "read" or last in ASKING or re.fullmatch(r"(get|list|check|search|count)_v\d+", last):
            return False, clip(("searches " if last in ("search", "query") else "gets ") + label.removeprefix("creates "))
    return True, label
