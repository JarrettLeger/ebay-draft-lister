from decimal import Decimal
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator
from . import grading


class Extraction(BaseModel):
    sport: str = ''
    season: str = ''
    manufacturer: str = ''
    league: str = ''
    country_of_origin: str = ''
    is_graded: bool = False
    grading_company: str = ''
    grade: str = ''
    certification_number: str = ''
    player: str
    set_name: str
    insert_name: str
    year: int | None
    team: str
    parallel: str
    card_number: str
    print_run: int | None
    is_rookie: bool
    is_auto: bool
    is_relic: bool
    images_match: bool | None
    warnings: list[str]


class Listing(BaseModel):
    model_config = ConfigDict(extra='forbid')
    player: str = ''
    set_name: str = ''
    insert_name: str = ''
    year: int | None = None
    team: str = ''
    parallel: str = ''
    card_number: str = ''
    print_run: int | None = Field(default=None, gt=0)
    is_rookie: bool = False
    is_auto: bool = False
    is_relic: bool = False
    title: str = Field(default='', max_length=80)
    description: str = ''
    price: Decimal | None = Field(default=None, gt=0, le=99999999, decimal_places=2)
    category_id: str = Field(default='261328', pattern=r'^\d+$')
    condition_id: str = Field(default='4000', pattern=r'^\d+$')
    reviewed: bool = False
    sport: str = Field(default='', max_length=120)
    season: str = Field(default='', max_length=80)
    manufacturer: str = Field(default='', max_length=120)
    league: str = Field(default='', max_length=120)
    country_of_origin: str = Field(default='', max_length=120)
    card_condition: str = Field(default='', pattern=r'^(?:Near Mint or Better|Excellent|Very Good|Poor)?$')
    is_graded: bool = False
    grading_company: str = Field(default='', max_length=40)
    grade: str = Field(default='', max_length=30)
    certification_number: str = Field(default='', max_length=30)

    @model_validator(mode='after')
    def graded_condition(self):
        if self.is_graded:
            self.grading_company=self.grading_company.strip().upper()
            self.grade=self.grade.strip()
            self.certification_number=self.certification_number.strip()
            self.condition_id='2750'
        elif self.condition_id=='2750':
            self.condition_id='4000'
        return self


def issues(card):
    listing = card['listing']
    result = []
    result.extend(grading.issues(listing))
    for field in ('player', 'set_name', 'title', 'description'):
        if not listing.get(field, '').strip():
            result.append(f'Missing {field}')
    if listing.get('print_run') and not re.search(r'(?<!\d)/' + str(listing['print_run']) + r'(?!\d)', listing.get('title', '')):
        result.append(f'Include /{listing["print_run"]} in the listing title')
    if not listing.get('reviewed'):
        result.append('Review listing and photo pairing')
    if not card.get('front_url') or (card.get('back') and not card.get('back_url')):
        result.append('Upload all photos')
    return result
