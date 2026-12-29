"""Offline, build-pinned Forever recipe reconciliation. No network access.

Source adapters/exporters must supply authorized manifests. The format is an
internal interchange contract, not a purported Wowhead or Blizzard API schema.
"""
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

SOURCES = ('wowhead_forever', 'forever_client', 'blizzard_api')
MAX_BYTES = 64 * 1024 * 1024
MAX_ID = 2**31 - 1
FIELDS = ('profession_id', 'profession_name', 'name', 'blizzard_recipe_id', 'recipe_item_ids', 'skill', 'reagents', 'outputs',
          'non_item_result', 'learn_sources', 'specialization_id', 'cooldown_seconds', 'binding')
LEARN_TYPES = {'trainer', 'drop', 'vendor', 'reputation', 'quest', 'specialization', 'other'}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                             allow_nan=False).encode()).hexdigest()


def integer(value, label, minimum=1, maximum=MAX_ID):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'Invalid {label}')
    return value


def string(value, label, limit=500):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(f'Invalid {label}')
    return value.strip()


def shape(value, required, optional=()):
    if not isinstance(value, dict) or set(required) - value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError('Invalid object fields')


def array(value, label, limit=100000):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f'Invalid {label} list')
    return value


def unique_by(values, key, label):
    keys = [key(v) for v in values]
    if len(set(keys)) != len(keys):
        raise ValueError(f'Duplicate {label}')
    return sorted(values, key=key)


def normalize_field(key, value):
    # Missing and explicit null are unknown (not a zero or an empty list).
    if value is None:
        return None
    if key in ('profession_id', 'blizzard_recipe_id', 'specialization_id'):
        return integer(value, key)
    if key in ('skill', 'cooldown_seconds'):
        return integer(value, key, 0)
    if key == 'recipe_item_ids':
        return unique_by([integer(v, 'learning item ID') for v in array(value, key, 100)], lambda v:v, 'learning item')
    if key in ('name', 'profession_name'):
        return string(value, key)
    if key == 'binding':
        if value not in ('boe', 'bop', 'unbound', 'account'):
            raise ValueError('Invalid binding')
        return value
    if key == 'non_item_result':
        shape(value, ('effect_id',))
        return {'effect_id': integer(value['effect_id'], 'effect ID')}
    if key == 'reagents':
        rows = []
        for entry in array(value, key, 200):
            shape(entry, ('item_id', 'quantity'))
            rows.append({'item_id': integer(entry['item_id'], 'reagent item ID'),
                         'quantity': integer(entry['quantity'], 'reagent quantity')})
        return unique_by(rows, lambda r:r['item_id'], 'reagent')
    if key == 'outputs':
        rows = []
        for entry in array(value, key, 200):
            shape(entry, ('item_id', 'min_quantity', 'max_quantity'))
            minimum = integer(entry['min_quantity'], 'minimum output')
            rows.append({'item_id': integer(entry['item_id'], 'output item ID'),
                         'min_quantity': minimum, 'max_quantity': integer(entry['max_quantity'], 'maximum output', minimum)})
        return unique_by(rows, lambda r:r['item_id'], 'output')
    if key == 'learn_sources':
        rows = []
        for entry in array(value, key, 500):
            shape(entry, ('type', 'id'))
            if entry['type'] not in LEARN_TYPES:
                raise ValueError('Invalid learn source type')
            rows.append({'type': entry['type'], 'id': integer(entry['id'], 'learn source ID')})
        return unique_by(rows, lambda r:(r['type'],r['id']), 'learn source')
    raise ValueError('Unknown field')


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON object key')
        result[key] = value
    return result


def read_manifest(path):
    with Path(path).open('rb') as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Recipe export exceeds size limit')
    return json.loads(raw, object_pairs_hook=_pairs)


def normalize_manifest(doc):
    shape(doc, ('schema_version', 'source', 'dataset', 'build', 'locale', 'captured_at',
                'authorization_ref', 'complete', 'inventory', 'records'), ('dataset_revision', 'excluded', 'adapter_summary'))
    if type(doc['schema_version']) is not int or doc['schema_version'] != 1 or doc['dataset'] != 'forever' or doc['source'] not in SOURCES:
        raise ValueError('Unsupported source, dataset or schema')
    if doc['locale'] != 'en_US':
        raise ValueError('Recipe identity reconciliation requires en_US')
    build = string(doc['build'], 'exact client build/hotfix key', 100)
    stamp = datetime.fromisoformat(string(doc['captured_at'], 'capture timestamp', 64))
    if stamp.utcoffset() is None:
        raise ValueError('Capture timestamp must carry timezone')
    authorization = string(doc['authorization_ref'], 'source authorization reference')
    revision = string(doc['dataset_revision'], 'source dataset revision', 150) if 'dataset_revision' in doc else None
    if type(doc['complete']) is not bool:
        raise ValueError('Invalid completeness flag')
    inventory = {}
    for entry in array(doc['inventory'], 'inventory', 1000):
        shape(entry, ('profession_id', 'spell_ids'))
        profession = integer(entry['profession_id'], 'inventory profession ID')
        if profession in inventory:
            raise ValueError('Duplicate inventory profession')
        inventory[profession] = unique_by([integer(v, 'inventory spell ID') for v in array(entry['spell_ids'], 'spell IDs')], lambda v:v, 'inventory spell')
    expected = {}
    for profession, spells in inventory.items():
        for spell in spells:
            if spell in expected:
                raise ValueError('Spell belongs to multiple inventory professions')
            expected[spell] = profession
    records = {}
    for entry in array(doc['records'], 'records'):
        shape(entry, ('spell_id', 'profession_id'), tuple(k for k in FIELDS if k != 'profession_id') + ('source_issues',))
        spell = integer(entry['spell_id'], 'spell ID')
        if spell in records:
            raise ValueError('Duplicate recipe spell ID')
        normalized = {k: normalize_field(k, entry[k]) for k in FIELDS if k in entry}
        if normalized['profession_id'] is None:
            raise ValueError('Recipe profession cannot be unknown')
        normalized['source_issues'] = unique_by([string(v, 'record issue', 200) for v in array(entry.get('source_issues', []), 'record issues', 50)],lambda v:v,'record issue')
        records[spell] = normalized
    wrong = sorted(spell for spell in expected.keys() & records.keys() if records[spell]['profession_id'] != expected[spell])
    missing = sorted(expected.keys() - records.keys())
    extra = sorted(records.keys() - expected.keys())
    if wrong or missing or extra:
        raise ValueError(f'Inventory mismatch: {len(missing)} missing, {len(extra)} extra, {len(wrong)} wrong profession')
    excluded = {}
    for entry in array(doc.get('excluded', []), 'excluded records'):
        shape(entry, ('spell_id', 'reason', 'profession_ids'))
        spell = integer(entry['spell_id'], 'excluded spell ID')
        if spell in excluded or spell in records:
            raise ValueError('Duplicate or contradictory exclusion')
        excluded[spell] = {'reason':string(entry['reason'],'exclusion reason',200),
                           'profession_ids':unique_by([integer(v,'excluded profession ID') for v in array(entry['profession_ids'],'excluded professions',30)],lambda v:v,'excluded profession')}
    if doc['complete'] and (not records or excluded):
        raise ValueError('Empty or excluded complete inventory')
    if 'adapter_summary' in doc:
        shape(doc['adapter_summary'],('input_rows','duplicate_rows','excluded_distinct'))
        for k,v in doc['adapter_summary'].items(): integer(v,k,0)
        summary=doc['adapter_summary']
        if summary['excluded_distinct']!=len(excluded) or summary['input_rows']!=len(records)+len(excluded)+summary['duplicate_rows']:
            raise ValueError('Adapter summary does not match recipe inventory')
    return {'source':doc['source'], 'build':build, 'locale':doc['locale'], 'captured_at':stamp.isoformat(),
            'authorization_ref':authorization, 'dataset_revision':revision, 'complete':doc['complete'], 'inventory':inventory,
            'records':records, 'excluded':excluded, 'adapter_summary':doc.get('adapter_summary'), 'manifest_hash':digest(doc)}


def reconcile(documents):
    """Produce explicit source coverage/conflicts; do not activate or write data.

    Client data is the preferred source for mechanical fields; Wowhead for
    learn sources and recipe item ID. Conflicting known values are quarantined,
    never silently selected. Missing API evidence stays visible as unverified.
    """
    sources = {}
    for doc in documents:
        manifest = normalize_manifest(doc)
        if manifest['source'] in sources:
            raise ValueError('Duplicate source export')
        sources[manifest['source']] = manifest
    if not sources or len({m['build'] for m in sources.values()}) != 1:
        raise ValueError('Exports must match a single exact Forever build/hotfix key')
    spells = sorted(set().union(*(set(m['records'])|set(m['excluded']) for m in sources.values())))
    result = []
    quarantined = []
    coverage = {}
    for source in SOURCES:
        manifest = sources.get(source)
        if not manifest:
            coverage[source] = {'status':'missing', 'missing_spell_ids':spells}
            continue
        coverage[source] = {k:manifest[k] for k in ('captured_at', 'authorization_ref', 'dataset_revision', 'complete', 'manifest_hash')}
        coverage[source].update({'status':'complete' if manifest['complete'] else 'partial',
                                 'profession_counts':{str(k):len(v) for k,v in sorted(manifest['inventory'].items())},
                                 'spell_ids':sorted(manifest['records']),
                                 'excluded':{str(k):v for k,v in sorted(manifest['excluded'].items())},
                                 'adapter_summary':manifest['adapter_summary'],
                                 'missing_spell_ids':sorted(set(spells)-manifest['records'].keys())})
    for spell in spells:
        values = {s:m['records'][spell] for s,m in sources.items() if spell in m['records']}
        merged = {'spell_id':spell}
        provenance = {}
        conflict = {}
        for field in FIELDS:
            known = {s:v[field] for s,v in values.items() if v.get(field) is not None}
            if not known:
                merged[field] = None
                continue
            if len({digest(v) for v in known.values()}) > 1:
                conflict[field] = known
                continue
            preferred = ('wowhead_forever','forever_client','blizzard_api') if field in ('learn_sources','recipe_item_ids','name','profession_name') else ('forever_client','wowhead_forever','blizzard_api')
            selected = next(s for s in preferred if s in known)
            merged[field] = known[selected]
            provenance[field] = {'selected':selected, 'agreed_sources':sorted(known)}
        # Empty item outputs are valid only when a non-item effect is evidenced.
        unresolved = [k for k in ('profession_id','name','reagents','outputs') if merged.get(k) is None]
        if not merged.get('outputs') and merged.get('non_item_result') is None:
            unresolved.append('output_or_effect')
        # A new recipe must not be published using only a single uncorroborated export.
        for field in ('profession_id','reagents','outputs'):
            if not {'wowhead_forever','forever_client'} <= set(provenance.get(field,{}).get('agreed_sources',[])):
                unresolved.append('crosscheck:'+field)
        if not merged.get('outputs') and merged.get('non_item_result') is not None and not {'wowhead_forever','forever_client'} <= set(provenance.get('non_item_result',{}).get('agreed_sources',[])):
            unresolved.append('crosscheck:non_item_result')
        source_issues = {s:v['source_issues'] for s,v in values.items() if v['source_issues']}
        exclusions = {s:m['excluded'][spell] for s,m in sources.items() if spell in m['excluded']}
        if conflict or unresolved or source_issues or exclusions:
            quarantined.append({'spell_id':spell,'conflicts':conflict,'unresolved':sorted(set(unresolved)),
                                'available_sources':sorted(values),'source_issues':source_issues,'exclusions':exclusions,
                                'candidate_fields':merged,'field_provenance':provenance})
            continue
        result.append({'recipe':merged,'digest':digest(merged),'field_provenance':provenance,
                       'available_sources':sorted(values),
                       'api_core_verified':all('blizzard_api' in provenance.get(k,{}).get('agreed_sources',[]) for k in ('profession_id','reagents','outputs') + (() if merged['outputs'] else ('non_item_result',)))})
    complete = (all(s in sources and sources[s]['complete'] for s in SOURCES)
                and not quarantined and all(not c['missing_spell_ids'] for c in coverage.values())
                and all(r['api_core_verified'] for r in result))
    return {'dataset':'forever', 'build':next(iter(sources.values()))['build'], 'coverage':coverage,
            'recipes':result, 'quarantined':quarantined, 'complete_candidate':complete,
            'counts':{'discovered':len(spells),'validated':len(result),'quarantined':len(quarantined)},
            'authorization_verified':False,
            'note':'Export declarations and matching IDs are not independent authorization or external completeness evidence.'}
