"""Append-only staging of authorized local source exports. No live publish path."""
from dataclasses import dataclass
from psycopg.types.json import Jsonb
from .db import connect
from .recipe_import import digest, reconcile


@dataclass(frozen=True)
class StagedBundle:
    run_id: int
    status: str
    discovered: int
    validated: int
    quarantined: int
    complete_candidate: bool


def stage_recipe_bundle(settings, documents, *, approved=False):
    """Explicit operator-only staging; source authorization remains unverified.

    Reconcile input before any database connection. Preserve every prior run
    and revision, including when a later source becomes incomplete. This is
    not the catalog publication gate and never mutates legacy data or quotes.
    """
    if approved is not True:
        raise PermissionError('Explicit recipe staging approval required')
    report = reconcile(documents)
    bundle_hash = digest({'format':2, 'source_hashes':{source:coverage.get('manifest_hash')
                 for source,coverage in report['coverage'].items()}})
    counts = report['counts']
    with connect(settings) as conn:
        conn.execute('SELECT pg_advisory_xact_lock(31874016)')
        prior = conn.execute('SELECT id FROM recipe_import_runs WHERE bundle_hash=%s',(bundle_hash,)).fetchone()
        if prior:
            return StagedBundle(prior['id'],'unchanged',**counts,complete_candidate=report['complete_candidate'])
        run_id = conn.execute('''INSERT INTO recipe_import_runs(bundle_hash,build,source_coverage,discovered,validated,quarantined,complete_candidate)
            VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
            (bundle_hash,report['build'],Jsonb(report['coverage']),counts['discovered'],counts['validated'],counts['quarantined'],report['complete_candidate'])).fetchone()['id']
        for entry in report['recipes']:
            recipe = entry['recipe']
            spell = recipe['spell_id']
            profession = recipe['profession_id']
            conn.execute('INSERT INTO profession_catalog(id) VALUES(%s) ON CONFLICT DO NOTHING',(profession,))
            conn.execute('INSERT INTO recipe_catalog(spell_id) VALUES(%s) ON CONFLICT DO NOTHING',(spell,))
            revision = conn.execute('''INSERT INTO recipe_revisions(spell_id,profession_id,build,content_hash,definition)
                VALUES(%s,%s,%s,%s,%s) ON CONFLICT(spell_id,build,content_hash) DO NOTHING RETURNING id''',
                (spell,profession,report['build'],entry['digest'],Jsonb(recipe))).fetchone()
            if revision:
                revision_id = revision['id']
                with conn.cursor() as cur:
                    cur.executemany('INSERT INTO recipe_reagents(revision_id,item_id,quantity) VALUES(%s,%s,%s)',
                                    [(revision_id,r['item_id'],r['quantity']) for r in recipe['reagents']])
                    cur.executemany('INSERT INTO recipe_outputs(revision_id,item_id,min_quantity,max_quantity) VALUES(%s,%s,%s,%s)',
                                    [(revision_id,r['item_id'],r['min_quantity'],r['max_quantity']) for r in recipe['outputs']])
                    cur.executemany('INSERT INTO recipe_learn_sources(revision_id,kind,source_id) VALUES(%s,%s,%s)',
                                    [(revision_id,r['type'],r['id']) for r in (recipe['learn_sources'] or [])])
            else:
                revision_id = conn.execute('SELECT id FROM recipe_revisions WHERE spell_id=%s AND build=%s AND content_hash=%s',
                                          (spell,report['build'],entry['digest'])).fetchone()['id']
            evidence = {'field_provenance':entry['field_provenance'],'available_sources':entry['available_sources']}
            conn.execute('''INSERT INTO recipe_import_entries(run_id,spell_id,status,revision_id,evidence,api_core_verified)
                VALUES(%s,%s,'validated',%s,%s,%s)''',(run_id,spell,revision_id,Jsonb(evidence),entry['api_core_verified']))
        with conn.cursor() as cur:
            cur.executemany('''INSERT INTO recipe_import_entries(run_id,spell_id,status,evidence,api_core_verified)
                VALUES(%s,%s,'quarantined',%s,false)''',[(run_id,entry['spell_id'],Jsonb(entry)) for entry in report['quarantined']])
    return StagedBundle(run_id,'staged',**counts,complete_candidate=report['complete_candidate'])


def staged_run(conn, run_id):
    """Read a precise staged run; does not imply publication."""
    run = conn.execute('SELECT * FROM recipe_import_runs WHERE id=%s',(run_id,)).fetchone()
    if run is None:
        return None
    entries = conn.execute('''SELECT e.spell_id,e.status,e.api_core_verified,e.evidence,r.definition,r.content_hash
         FROM recipe_import_entries e LEFT JOIN recipe_revisions r ON r.id=e.revision_id
         WHERE e.run_id=%s ORDER BY e.spell_id''',(run_id,)).fetchall()
    return {'run':run,'entries':entries,'published':False,'authorization_verified':False}
