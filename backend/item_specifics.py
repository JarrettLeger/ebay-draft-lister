"""Seller Hub CSV item specifics from reviewed evidence and saved preferences."""
import re

FIELDS = dict(sport='', season='', manufacturer='', league='', country_of_origin='', card_condition='')
POLICIES = ('shipping_policy','payment_policy','return_policy','item_location','default_card_condition')
CONDITIONS = {'Near Mint or Better':'400010','Excellent':'400011','Very Good':'400012','Poor':'400013'}
COLUMNS = ['C:Sport','C:Player/Athlete','C:Season','C:Manufacturer','C:Parallel/Variety','C:Features',
           'C:Set','C:Team','C:League','C:Autographed','C:Card Number','C:Type','C:Year Manufactured',
           'C:Country of Origin','CD:Card Condition - (ID: 40001)','Shipping profile name','Payment profile name',
           'Return profile name','Location']


def resolved(item):
    result={**FIELDS,**item}
    text=' '.join(str(item.get(k) or '') for k in ('set_name','title'))
    if not result['manufacturer']:
        brand=re.search(r'\b(Topps|Panini)\b',text,re.I)
        if brand:result['manufacturer']=brand[1].title()
    if not result['season']:
        season=re.search(r'\b(20\d{2})[-/](\d{2}|20\d{2})\b',text)
        if season:result['season']=season[0]
    if not result['sport'] and re.search(r'\b(UEFA|FIFA|Soccer|Premier League|Bundesliga|MLS|NWSL)\b',text,re.I):
        result['sport']='Soccer'
    if not result['league']:
        for phrase in ('UEFA Champions League','UEFA Europa League','Premier League','Bundesliga','MLS','NWSL'):
            if phrase.casefold() in text.casefold():result['league']=phrase;break
    return result


def values(item, preferences):
    item=resolved(item)
    parallel=item.get('parallel','')
    if parallel.lower().strip() in ('common','base','regular','standard'):parallel=''
    features=[label for key,label in (('is_rookie','Rookie'),('is_auto','Autograph'),('is_relic','Memorabilia')) if item.get(key)]
    if item.get('print_run'):features.append('Serial Numbered')
    if item.get('insert_name'):features.append('Insert')
    condition='' if item.get('is_graded') else CONDITIONS.get(item.get('card_condition') or preferences.get('default_card_condition',''),'')
    return [item['sport'],item.get('player',''),item['season'],item['manufacturer'],parallel,'|'.join(features),
            item.get('set_name',''),item.get('team',''),item['league'],'Yes' if item.get('is_auto') else 'No',
            item.get('card_number',''),'Sports Trading Card',item.get('year') or '',item['country_of_origin'],condition,
            preferences.get('shipping_policy',''),preferences.get('payment_policy',''),preferences.get('return_policy',''),preferences.get('item_location','')]
