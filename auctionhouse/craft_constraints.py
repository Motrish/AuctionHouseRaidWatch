"""Conservative immediate-crafting policy; no guessed cooldown durations."""
import re

TRANSMUTATION=re.compile(r"\btransmut\w*\b",re.IGNORECASE)
DURATION=r"(?P<amount>\d+(?:[.,]\d+)?)\s*(?:sek(?:unde[n]?)?\.?|sec(?:ond[s]?)?\.?|s|min(?:ute[ns]?)?\.?|std\.?|stunde[n]?|hours?|hrs?\.?|h|tage?n?|days?|d)"
COOLDOWN_TEXT=re.compile(
    rf"^\s*(?:(?:abklingzeit|cooldown)\s*:?\s*{DURATION}|{DURATION.replace('?P<amount>','?P<amount_after>')}\s*(?:abklingzeit|cooldown))\s*\.?\s*$",
    re.IGNORECASE,
)

def visual_cooldown(lines):
    """Only standalone cooldown labels of the recipe/spell, never item-use prose."""
    for line in lines or []:
        if line=="Abklingzeit vorhanden (Dauer unbekannt)":
            return True
        if isinstance(line,str) and (match:=COOLDOWN_TEXT.fullmatch(line)):
            amount=match.group("amount") or match.group("amount_after")
            if float(amount.replace(",","."))>0:
                return True
    return False

def explicit_cooldown(value):
    """Inspect an explicit Blizzard cooldown field, not arbitrary description text."""
    if type(value) in (int,float):
        return value>0
    if isinstance(value,str):
        # The field itself identifies the duration; its unit need not be known.
        return any(float(n.replace(",","."))>0 for n in re.findall(r"\d+(?:[.,]\d+)?",value))
    if isinstance(value,dict):
        return any(explicit_cooldown(value.get(k)) for k in (
            "value","duration","seconds","milliseconds","display_string","de_DE","en_GB"
        ))
    return False

def restricted(recipe):
    if recipe.get("cooldown_limited") is True or explicit_cooldown(recipe.get("cooldown")):
        return True
    names=[recipe.get("name")]
    names.extend(m.get("category") for m in recipe.get("memberships") or [] if isinstance(m,dict))
    # Operator's rule: transmutation is not automatic, even where Blizzard did
    # not report exact durations or cooldown availability for this character.
    return any(isinstance(n,str) and TRANSMUTATION.search(n) for n in names)

def with_visual_cooldown(recipe,lines):
    if visual_cooldown(lines):
        return {**recipe,"cooldown_limited":True}
    return recipe
