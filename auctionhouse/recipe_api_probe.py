"""Bounded, opt-in Blizzard Forever profession/recipe source audit (#10).

Retail endpoint documentation is a hypothesis, not proof of Forever support.
No database, worker, full inventory, configuration loader or production secret.
"""
from dataclasses import dataclass, field
from .blizzard import Blizzard
from .http import TransportError
from .recipe_import import integer


@dataclass(frozen=True)
class ProbeSettings:
    blizzard_id: str = field(repr=False)
    blizzard_secret: str = field(repr=False)
    region: str = 'eu'


def ids_from(rows, label):
    if not isinstance(rows,list):
        raise ValueError(f'Unexpected {label} list')
    ids = [integer(row.get('id') if isinstance(row,dict) else None,label+' ID') for row in rows]
    if len(set(ids))!=len(ids):
        raise ValueError(f'Duplicate {label} ID')
    return sorted(ids)


def probe(client, *, approved=False, profession_id=171, tier_id=None, recipe_id=None):
    if approved is not True:
        raise PermissionError('Explicit test application probe approval required')
    if client.s.region!='eu':
        raise ValueError('Recipe source audit is limited to EU Forever')
    profession_id=integer(profession_id,'profession ID')
    if tier_id is not None: tier_id=integer(tier_id,'tier ID')
    if recipe_id is not None: recipe_id=integer(recipe_id,'recipe ID')
    result={'namespace':'static-forever-eu','locale':'en_GB','requests':[],
            'status':'unverified','full_inventory':False,'publication_authorized':False}
    def get(path):
        # Construct only fixed known routes from validated numeric IDs. Never
        # trust or request URLs embedded in a returned response body.
        try:
            data, headers=client.get(path,namespace='static',locale='en_GB')
        except TransportError:
            result['requests'].append({'path':path,'status':'transport_error'})
            raise
        if not isinstance(data,dict):
            result['requests'].append({'path':path,'status':'invalid_shape'})
            raise ValueError('Expected JSON object')
        # No body values, raw headers, token, or credentials in the report.
        result['requests'].append({'path':path,'status':'response','field_count':len(data),
                                   'has_last_modified':bool(headers.get('Last-Modified'))})
        return data
    try:
        root=get('/data/wow/profession/index')
        professions=ids_from(root.get('professions'),'profession')
        result['profession_ids']=professions
        if profession_id not in professions:
            raise ValueError('Selected profession absent from index')
        profession=get(f'/data/wow/profession/{profession_id}')
        if profession.get('id')!=profession_id:
            raise ValueError('Unexpected profession identity')
        tiers=ids_from(profession.get('skill_tiers'),'skill tier')
        result['skill_tier_ids']=tiers
        selected_tier=tier_id if tier_id is not None else (tiers[0] if tiers else None)
        if selected_tier not in tiers:
            raise ValueError('Selected skill tier absent from profession')
        tier=get(f'/data/wow/profession/{profession_id}/skill-tier/{selected_tier}')
        if tier.get('id')!=selected_tier:
            raise ValueError('Unexpected skill tier identity')
        categories=tier.get('categories')
        if not isinstance(categories,list) or not all(isinstance(c,dict) for c in categories):
            raise ValueError('Unexpected category list')
        recipes=sorted(set(r for category in categories for r in ids_from(category.get('recipes'),'recipe')))
        result['sample_tier_recipe_ids']=recipes
        selected_recipe=recipe_id if recipe_id is not None else (recipes[0] if recipes else None)
        if selected_recipe not in recipes:
            raise ValueError('Selected recipe absent from skill tier')
        recipe=get(f'/data/wow/recipe/{selected_recipe}')
        if recipe.get('id')!=selected_recipe:
            raise ValueError('Unexpected recipe identity')
        result.update({'status':'sample_available','selected_recipe_id':selected_recipe,
                       'recipe_field_presence':{k:k in recipe for k in ('id','name','spell','crafted_item','crafted_quantity','reagents','rank','profession','skill_tier')}})
    except TransportError as exc:
        # TransportError message is sanitized upstream. Do not retry a 429,
        # 401, 5xx or a missing namespace in this one-shot probe.
        result['status']='transport_error'; result['detail']=str(exc); result['retry_after_seconds']=exc.retry_after
    except (ValueError,TypeError):
        # Do not expose malformed upstream scalar values through exception text.
        result['status']='schema_or_scope_unverified'; result['detail']='Unexpected source schema, identity or selection'
    return result


def main():
    import argparse
    import json
    import os
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-test-probe',action='store_true',help='Use dedicated registered Blizzard test application; no DB access')
    parser.add_argument('--profession-id',type=int,default=171)
    parser.add_argument('--tier-id',type=int)
    parser.add_argument('--recipe-id',type=int)
    args=parser.parse_args()
    if not args.execute_test_probe:
        parser.error('Probe not enabled; supply --execute-test-probe and dedicated test application credentials')
    ident=os.getenv('AH_RECIPE_PROBE_CLIENT_ID'); secret=os.getenv('AH_RECIPE_PROBE_CLIENT_SECRET')
    if not ident or not secret:
        parser.error('Dedicated AH_RECIPE_PROBE_CLIENT_ID and AH_RECIPE_PROBE_CLIENT_SECRET required')
    result=probe(Blizzard(ProbeSettings(ident,secret)),approved=True,profession_id=args.profession_id,tier_id=args.tier_id,recipe_id=args.recipe_id)
    print(json.dumps(result,sort_keys=True,indent=2))
    if result['status']!='sample_available':
        parser.exit(1)


if __name__=='__main__':
    main()
