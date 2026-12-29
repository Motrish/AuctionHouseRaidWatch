"""Convert a local Profit client-derived JSON export into a partial import candidate.

This is an offline interchange adapter, not an external runtime dependency.
The upstream project is MIT-licensed software; storage/redistribution of data
from other sources must still be independently authorized. Skip inferred or
third-party learning sources completely. Never declare this narrow corpus complete.
"""
from collections import defaultdict
from .recipe_import import array, digest, integer, normalize_manifest, string

# Stable SkillLine IDs documented by the upstream DB2 exporter.
PROFESSIONS = {'Blacksmithing':164,'Leatherworking':165,'Alchemy':171,'Cooking':185,
               'Mining':186,'Tailoring':197,'Engineering':202,'Enchanting':333,'First Aid':129}


def convert_profit(doc, *, captured_at, authorization_ref, build_key=None):
    if not isinstance(doc, dict):
        raise ValueError('Invalid client-derived export')
    build = string(doc.get('build'), 'client build', 50)
    source_hash = digest(doc)
    # The source records a client build, not a fully verified hotfix fingerprint.
    # Do not silently equate it with another source's build+hotfix snapshot.
    exact = build_key if build_key is not None else f'{build}+hotfix-unverified:{source_hash[:16]}'
    if not isinstance(exact,str) or not exact.startswith(build+'+') or len(exact)<=len(build)+1:
        raise ValueError('Build key must include the export build and explicit hotfix revision')
    candidates = defaultdict(list)
    count = 0
    for row in array(doc.get('recipes'),'client recipe records'):
        if not isinstance(row,dict):
            raise ValueError('Invalid client recipe row')
        spell = integer(row.get('spell'),'spell ID')
        profession = PROFESSIONS.get(row.get('profession'))
        if profession is None:
            raise ValueError('Unknown client-export profession; update explicit mapping')
        materials = row.get('reagents')
        reagents = None if materials is None else [{'item_id':integer(r['item'],'reagent ID'),
                  'quantity':integer(r['count'],'reagent quantity')} for r in array(materials,'reagents',200)]
        if reagents is not None:
            reagents.sort(key=lambda r:r['item_id'])
        product = row.get('makes')
        outputs = None
        if product is not None:
            amount = integer(product['count'],'output quantity')
            outputs = [{'item_id':integer(product['item'],'output item ID'),'min_quantity':amount,'max_quantity':amount}]
        items = row.get('recipe_items')
        # Learning item IDs are in the client exporter. Do not copy Zockify's
        # texts, speculative trainer classification, or blended skill evidence.
        learning_items = None if items is None else sorted({integer(r['item'],'learning item ID') for r in array(items,'recipe items',100)})
        issues = sorted({string(v,'source issue',100) for v in array(row.get('issues',[]),'source issues',50)})
        if outputs is None:
            issues.append('output_effect_unverified')
        candidate = {'spell_id':spell,'profession_id':profession,'profession_name':row['profession'],
                     'name':row.get('name'),'reagents':reagents,'outputs':outputs,
                     'recipe_item_ids':learning_items,'source_issues':sorted(set(issues))}
        candidates[spell].append(candidate)
        count += 1
    inventory = defaultdict(list)
    records = []
    excluded = []
    duplicate_rows = 0
    for spell, rows in sorted(candidates.items()):
        duplicate_rows += len(rows)-1
        if len({digest(row) for row in rows})!=1:
            excluded.append({'spell_id':spell,'reason':'conflicting_or_multi_profession_spell',
                             'profession_ids':sorted({r['profession_id'] for r in rows})})
            continue
        records.append(rows[0])
        inventory[rows[0]['profession_id']].append(spell)
    manifest = {'schema_version':1,'dataset':'forever','source':'forever_client','build':exact,
                'dataset_revision':'profit-json-sha256:'+source_hash,'locale':'en_US',
                'captured_at':captured_at,'authorization_ref':authorization_ref,'complete':False,
                'inventory':[{'profession_id':k,'spell_ids':v} for k,v in sorted(inventory.items())],
                'records':records,'excluded':excluded,
                'adapter_summary':{'input_rows':count,'duplicate_rows':duplicate_rows,'excluded_distinct':len(excluded)}}
    normalize_manifest(manifest)
    return manifest
