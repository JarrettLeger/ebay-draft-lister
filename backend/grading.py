"""Verified slab-label details; never estimate the condition of a raw card."""
DEFAULTS = dict(is_graded=False, grading_company='', grade='', certification_number='')
PSA_GRADES = ['10','9','8.5','8','7.5','7','6.5','6','5.5','5','4.5','4','3.5','3','2.5','2','1.5','1','Authentic']
GRADE_IDS = {'10':'275020','9':'275022','8.5':'275023','8':'275024','7.5':'275025','7':'275026',
             '6.5':'275027','6':'275028','5.5':'275029','5':'2750210','4.5':'2750211','4':'2750212',
             '3.5':'2750213','3':'2750214','2.5':'2750215','2':'2750216','1.5':'2750217','1':'2750218','Authentic':'2750219'}
CSV_COLUMNS = ['CD:Professional Grader - (ID: 27501)','CD:Grade - (ID: 27502)','CDA:Certification Number - (ID: 27503)']


def label(card):
    if card.get('is_graded') and card.get('grading_company') and card.get('grade'):
        return card['grading_company'].strip().upper()+' '+card['grade'].strip()
    return ''


def issues(card):
    result=[]
    if card.get('is_graded'):
        if card.get('grading_company')!='PSA':result.append('Confirm PSA grading company; other graders are not supported yet')
        if card.get('grade') not in PSA_GRADES:result.append('Read and confirm the PSA grade from the slab label')
        cert=card.get('certification_number','')
        if not cert or not cert.isascii() or not cert.isdigit() or len(cert)>30:result.append('Read and confirm the PSA certification number')
        if card.get('condition_id')!='2750':result.append('Use Graded condition for a PSA slab')
        token=label(card)
        if token and token not in card.get('title',''):result.append('Include '+token+' in the listing title')
    return result
