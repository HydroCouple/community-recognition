"""Turn detected candidates into the week's proposals."""

from datetime import date

from recognition.model import row_key


def propose(candidates, vocab, awarded, rejected, held, revoked, optout, is_bot,
            previous_pending, today):
    """Return (proposal rows, dropped [(candidate, reason)]).

    A candidate is dropped if its badge isn't in BADGES.md, it would go to a
    bot, the person opted out, the badge was revoked or already awarded, a
    reviewer rejected this exact evidence, or a reviewer is holding it.
    For each person and badge, the earliest evidence wins. A proposal that was
    already pending keeps its original detection date.
    """
    today_iso = today.isoformat()
    rejected_evidence = {(row["login"].lower(), row["badge"], row["evidence"]) for row in rejected}
    holding = {row_key(row) for row in held if row["until"] > today_iso}
    first_seen = {row_key(row): row["detected_at"] for row in previous_pending}

    dropped = []
    best = {}
    for candidate in candidates:
        login = candidate.login.lower()
        reason = None
        if candidate.badge not in vocab:
            reason = "badge not in BADGES.md"
        elif is_bot(candidate.login):
            reason = "bot account"
        elif login in optout:
            reason = "opted out"
        elif candidate.key in revoked:
            reason = "revoked"
        elif candidate.key in awarded:
            reason = "already awarded"
        elif (login, candidate.badge, candidate.evidence) in rejected_evidence:
            reason = "rejected by a reviewer"
        elif candidate.key in holding:
            reason = "held by a reviewer"
        if reason:
            dropped.append((candidate, reason))
            continue
        current = best.get(candidate.key)
        if current is None or (candidate.occurred_at, candidate.evidence) < (
                current.occurred_at, current.evidence):
            best[candidate.key] = candidate

    order = list(vocab)
    rows = [
        candidate.to_row(first_seen.get(key, today_iso))
        for key, candidate in sorted(best.items(),
                                     key=lambda item: (order.index(item[0][1]), item[0][0]))
    ]
    return rows, dropped


def is_stale(row, today, days=30):
    return (today - date.fromisoformat(row["detected_at"][:10])).days > days
