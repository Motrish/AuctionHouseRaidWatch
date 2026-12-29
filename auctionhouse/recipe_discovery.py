"""Pure daily/weekly discovery planning and conservative recipe diffs (#17).

No network, persistence, scheduler registration or publication. Runtime must
persist completed slots and use locks/leases before activating these plans.
"""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UTC=timezone.utc


def aware(value,label):
    if not isinstance(value,datetime) or value.utcoffset() is None:
        raise ValueError(f'{label} must be timezone aware')
    return value.astimezone(UTC)


def local_slot(day,zone):
    # Fold zero selects the first occurrence if a configurable zone repeats
    # 03:00; conversion back through UTC advances a nonexistent time safely.
    return datetime.combine(day,time(3),tzinfo=zone).astimezone(UTC)


def plan_discovery(now, *, last_daily_slot=None, last_full_slot=None, last_build=None,
                   observed_build=None, timezone_name='Europe/Berlin', weekly_day=6):
    """Return the latest due logical slot only (catch up, not replay backlog).

    Slot watermarks advance only after an operator-approved successful run.
    Weekly full reconciliation defaults to Sunday at the same local time; an
    observed build change triggers discovery even after today's successful run.
    A weekly backlog takes precedence over a daily/build-only delta.
    """
    current=aware(now,'now'); zone=ZoneInfo(timezone_name)
    if type(weekly_day) is not int or not 0<=weekly_day<=6:
        raise ValueError('Invalid weekly day')
    local_day=current.astimezone(zone).date()
    due_day=local_day if local_slot(local_day,zone)<=current else local_day-timedelta(days=1)
    daily=local_slot(due_day,zone)
    next_daily=local_slot(due_day+timedelta(days=1),zone)
    full_day=due_day-timedelta(days=(due_day.weekday()-weekly_day)%7)
    weekly=local_slot(full_day,zone)
    previous_daily=aware(last_daily_slot,'last daily slot') if last_daily_slot is not None else None
    previous_full=aware(last_full_slot,'last full slot') if last_full_slot is not None else None
    if (previous_daily and previous_daily>current) or (previous_full and previous_full>current):
        raise ValueError('Future successful slot watermark')
    build_changed=observed_build is not None and observed_build!=last_build
    full_due=previous_full is None or previous_full<weekly
    daily_due=previous_daily is None or previous_daily<daily
    kind='full' if full_due else 'delta' if daily_due or build_changed else None
    return {'kind':kind,'daily_slot':daily,'weekly_slot':weekly,
            'next_daily':next_daily,'next_weekly':local_slot(full_day+timedelta(days=7),zone),
            'build_changed':build_changed,'reason':('weekly_or_initial_full' if full_due else 'daily' if daily_due else 'build_changed' if build_changed else 'not_due')}


def compare_runs(previous,current):
    """Compare immutable staged reports without treating absence as deletion.

    The content hash represents a recipe definition; same content across a new
    build is not a mechanical change. Source coverage and quarantine are
    reported separately. An absent ID never becomes an automatic archive.
    """
    def entries(run):
        rows={} if run is None else {e['spell_id']:e for e in run['entries']}
        if run is not None and len(rows)!=len(run['entries']):
            raise ValueError('Duplicate staged spell ID')
        return rows
    old=entries(previous); new=entries(current)
    if current is None:
        raise ValueError('Current staged run is required')
    added=[]; changed=[]; unchanged=[]; resolved=[]; quarantined=[]
    for spell, row in sorted(new.items()):
        if row['status']=='quarantined':
            quarantined.append(spell); continue
        if row['status']!='validated' or not row.get('content_hash'):
            raise ValueError('Unrecognized staged recipe status or missing revision')
        prior=old.get(spell)
        if prior is None: added.append(spell)
        elif prior['status']=='quarantined': resolved.append(spell)
        elif prior['content_hash']!=row['content_hash']: changed.append(spell)
        else: unchanged.append(spell)
    missing=sorted(old.keys()-new.keys())
    build=current['run']['build']
    return {'previous_run_id':previous['run']['id'] if previous else None,'current_run_id':current['run']['id'],
            'previous_build':previous['run']['build'] if previous else None,'current_build':build,
            'build_changed':bool(previous and previous['run']['build']!=build),
            'complete_candidate':current['run']['complete_candidate'],'added':added,'changed':changed,
            'unchanged':unchanged,'resolved':resolved,'quarantined':quarantined,'missing':missing,
            'archive_candidates_require_independent_review':missing,'archived':[]}
