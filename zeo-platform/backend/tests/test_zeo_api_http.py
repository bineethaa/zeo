"""HTTP contract tests with synthetic Mongo-compatible storage; no live services."""
import unittest
import mongomock
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from zeo_api import create_zeo_router

class Cursor:
 def __init__(self,c): self.c=c
 def sort(self,*args): self.c=self.c.sort(*args);return self
 def limit(self,n): self.c=self.c.limit(n);return self
 async def to_list(self,n): return list(self.c)[:n]
class Collection:
 def __init__(self,c):self.c=c
 async def find_one(self,*args):return self.c.find_one(*args)
 async def insert_one(self,*args):return self.c.insert_one(*args)
 async def update_one(self,*args,**kwargs):return self.c.update_one(*args,**kwargs)
 def find(self,*args):return Cursor(self.c.find(*args))
class Database:
 def __init__(self,d):self.d=d
 def __getattr__(self,k):return Collection(self.d[k])

class ZeoHttpTests(unittest.TestCase):
 def setUp(self):
  self.db=mongomock.MongoClient().zeo_test
  self.db.zeo_memberships.create_index([('organization_id',1),('child_id',1),('user_id',1)],unique=True)
  self.db.zeo_summary_reviews.create_index([('organization_id',1),('child_id',1),('summary_id',1),('user_id',1)],unique=True)
  self.db.users.insert_one(dict(user_id='teacher1',name='Synthetic Teacher',status='active'))
  self.user={'user_id':'parent1','role':'parent'}
  async def identity():
   if self.user is None:raise HTTPException(401,'Sign in required')
   return self.user
  app=FastAPI();app.include_router(create_zeo_router(Database(self.db),identity));self.client=TestClient(app)
  self.db.zeo_children.insert_one(dict(child_id='child1',organization_id='org1',status='active'))
  self.db.zeo_memberships.insert_one(dict(membership_id='m1',user_id='parent1',child_id='child1',organization_id='org1',status='active',role='parent',scope='guardian',display_name='Synthetic Parent'))
  for sid,extra in [('visible',{}),('draft',{'status':'draft'}),('other-audience',{'audience_user_ids':['other']}),('other-org',{'organization_id':'org2'})]:
   self.db.zeo_shared_summaries.insert_one(dict(summary_id=sid,child_id='child1',organization_id=extra.get('organization_id','org1'),status=extra.get('status','published'),audience_user_ids=extra.get('audience_user_ids',['parent1']),summary='Synthetic summary',private_note='MUST NEVER LEAK',published_at='2026-11-02'))
 def test_published_audience_scoped_projection(self):
  r=self.client.get('/api/zeo/children/child1/summaries');self.assertEqual(r.status_code,200)
  self.assertEqual([x['summary_id'] for x in r.json()],['visible']);self.assertNotIn('private_note',r.text);self.assertNotIn('MUST NEVER LEAK',r.text)
 def test_cross_child_and_unknown_child_are_indistinguishable(self):
  self.db.zeo_children.insert_one(dict(child_id='child2',organization_id='org1',status='active'))
  responses=[self.client.get('/api/zeo/children/'+c+'/summaries') for c in ['child2','unknown']]
  self.assertEqual(responses[0].status_code,404);self.assertEqual(responses[0].json(),responses[1].json())
 def test_revocation_takes_effect_on_next_request(self):
  self.assertEqual(self.client.get('/api/zeo/children/child1/summaries').status_code,200)
  self.db.zeo_memberships.update_one({'membership_id':'m1'},{'$set':{'status':'revoked'}})
  self.assertEqual(self.client.get('/api/zeo/children/child1/summaries').status_code,404)
 def test_parent_can_read_circle_but_teacher_cannot_manage_it(self):
  self.assertEqual(self.client.get('/api/zeo/children/child1/circle').status_code,200)
  self.db.zeo_memberships.update_one({'membership_id':'m1'},{'$set':{'role':'teacher','scope':'discussion'}})
  self.assertEqual(self.client.get('/api/zeo/children/child1/circle').status_code,404)
 def test_super_admin_has_no_membership_bypass(self):
  self.user={'user_id':'admin','role':'super_admin'}
  self.assertEqual(self.client.get('/api/zeo/children/child1/summaries').status_code,404)
 def test_authentication_required(self):
  self.user=None
  self.assertEqual(self.client.get('/api/zeo/children/child1/summaries').status_code,401)
 def test_expired_membership_denied(self):
  self.db.zeo_memberships.update_one({'membership_id':'m1'},{'$set':{'expires_at':'2000-01-01T00:00:00Z'}})
  self.assertEqual(self.client.get('/api/zeo/children/child1/summaries').status_code,404)

 def test_invitation_acceptance_and_revocation(self):
  url='/api/zeo/children/child1'
  payload=dict(recipient_user_id='teacher1',role='teacher',scope='discussion')
  r=self.client.post(url+'/invitations',json=payload);self.assertEqual(r.status_code,201)
  mid=r.json()['membership_id']
  self.assertEqual(self.client.post(url+'/invitations',json=payload).status_code,409)
  self.assertEqual(self.client.post(url+'/invitations/'+mid+'/accept').status_code,404)
  self.user={'user_id':'teacher1','role':'teacher'}
  self.assertEqual(self.client.get(url+'/summaries').status_code,404)
  self.assertEqual(self.client.post(url+'/invitations/'+mid+'/accept').status_code,200)
  self.assertEqual(self.client.post(url+'/invitations/'+mid+'/accept').status_code,404)
  self.assertEqual(self.client.get(url+'/summaries').status_code,200)
  self.user={'user_id':'parent1','role':'parent'}
  self.assertEqual(self.client.post(url+'/circle/'+mid+'/revoke').status_code,200)
  self.user={'user_id':'teacher1','role':'teacher'}
  self.assertEqual(self.client.get(url+'/summaries').status_code,404)
 def test_invitation_cannot_grant_professional_or_parent_capabilities(self):
  for role,scope in [('parent','guardian'),('therapist','professional'),('super_admin','discussion')]:
   r=self.client.post('/api/zeo/children/child1/invitations',json=dict(recipient_user_id='teacher1',role=role,scope=scope))
   self.assertEqual(r.status_code,422)
 def test_expired_invitation_cannot_be_accepted(self):
  from datetime import datetime, timezone
  url='/api/zeo/children/child1'
  r=self.client.post(url+'/invitations',json=dict(recipient_user_id='teacher1',role='teacher',scope='summaries'))
  mid=r.json()['membership_id']
  self.db.zeo_memberships.update_one({'membership_id':mid},{'$set':{'expires_at':datetime(2000,1,1,tzinfo=timezone.utc)}})
  self.user={'user_id':'teacher1','role':'teacher'}
  self.assertEqual(self.client.post(url+'/invitations/'+mid+'/accept').status_code,409)
  self.assertEqual(self.db.zeo_memberships.find_one({'membership_id':mid})['status'],'pending')
 def test_revoked_inviter_cannot_activate_pending_member(self):
  url='/api/zeo/children/child1'
  r=self.client.post(url+'/invitations',json=dict(recipient_user_id='teacher1',role='teacher',scope='summaries'))
  mid=r.json()['membership_id']
  self.db.zeo_memberships.update_one({'membership_id':'m1'},{'$set':{'status':'revoked'}})
  self.user={'user_id':'teacher1','role':'teacher'}
  self.assertEqual(self.client.post(url+'/invitations/'+mid+'/accept').status_code,404)

 def add_professional(self, uid='professional1', role='therapist'):
  self.db.zeo_memberships.insert_one(dict(membership_id='m-'+uid,user_id=uid,
   child_id='child1',organization_id='org1',status='active',role=role,scope='professional'))
  self.user={'user_id':uid,'name':'Synthetic Professional','role':role}

 def test_private_note_is_author_only_and_never_in_shared_projection(self):
  self.add_professional()
  url='/api/zeo/children/child1'
  r=self.client.post(url+'/private-notes',json={'text':'PRIVATE SYNTHETIC DRAFT'})
  self.assertEqual(r.status_code,201)
  self.assertIn('PRIVATE SYNTHETIC DRAFT',self.client.get(url+'/private-notes').text)
  self.add_professional('professional2','special_educator')
  self.assertEqual(self.client.get(url+'/private-notes').json(),[])
  for user in [{'user_id':'parent1','role':'parent'}, {'user_id':'admin','role':'super_admin'}]:
   self.user=user
   self.assertEqual(self.client.get(url+'/private-notes').status_code,404)
   self.assertNotIn('PRIVATE SYNTHETIC DRAFT',self.client.get(url+'/summaries').text)

 def test_publish_validates_audience_and_rejects_private_fields(self):
  self.add_professional()
  url='/api/zeo/children/child1/summaries'
  payload=dict(summary='Shared synthetic follow-up',next_steps='Prepare picture plan',audience_user_ids=['parent1'])
  self.assertEqual(self.client.post(url,json={**payload,'private_note':'secret'}).status_code,422)
  for recipient in ['unknown','teacher1']:
   self.assertEqual(self.client.post(url,json={**payload,'audience_user_ids':[recipient]}).status_code,422)
  r=self.client.post(url,json=payload);self.assertEqual(r.status_code,201)
  self.user={'user_id':'parent1','role':'parent'}
  visible=self.client.get(url).json()
  self.assertTrue(any(x['summary']=='Shared synthetic follow-up' for x in visible))
  self.assertTrue(all('author_user_id' not in x and 'audience_user_ids' not in x for x in visible))
  self.assertEqual(self.client.post(url,json=payload).status_code,404)

 def test_revoked_professional_cannot_write_and_cross_child_denied(self):
  self.add_professional()
  self.db.zeo_children.insert_one(dict(child_id='child2',organization_id='org1',status='active'))
  self.assertEqual(self.client.post('/api/zeo/children/child2/private-notes',json={'text':'no'}).status_code,404)
  self.db.zeo_memberships.update_one({'user_id':'professional1'},{'$set':{'status':'revoked'}})
  self.assertEqual(self.client.post('/api/zeo/children/child1/private-notes',json={'text':'no'}).status_code,404)

 def test_blank_followup_is_not_published(self):
  self.add_professional()
  url='/api/zeo/children/child1'
  self.assertEqual(self.client.post(url+'/private-notes',json={'text':'   '}).status_code,422)
  self.assertEqual(self.client.post(url+'/summaries',json=dict(summary=' ',next_steps='Next',audience_user_ids=['parent1'])).status_code,422)

 def test_review_is_idempotent_and_returns_only_current_recipients_receipt(self):
  url='/api/zeo/children/child1'
  first=self.client.post(url+'/summaries/visible/review')
  self.assertEqual(first.status_code,200)
  self.assertEqual(first.json(),self.client.post(url+'/summaries/visible/review').json())
  self.assertEqual(self.db.zeo_summary_reviews.count_documents({}),1)
  receipt=self.client.get(url+'/summary-reviews').json()
  self.assertEqual([r['summary_id'] for r in receipt],['visible'])
  self.assertNotIn('user_id',receipt[0])
  self.add_professional()
  self.assertEqual(self.client.get(url+'/summary-reviews').json(),[])
  self.assertEqual(self.client.post(url+'/summaries/visible/review').status_code,404)

 def test_draft_wrong_audience_and_wrong_org_cannot_be_reviewed(self):
  for sid in ['draft','other-audience','other-org','unknown']:
   self.assertEqual(self.client.post('/api/zeo/children/child1/summaries/'+sid+'/review').status_code,404)
  self.assertEqual(self.db.zeo_summary_reviews.count_documents({}),0)

 def test_review_disappears_when_summary_audience_or_membership_revoked(self):
  url='/api/zeo/children/child1'
  self.assertEqual(self.client.post(url+'/summaries/visible/review').status_code,200)
  self.db.zeo_shared_summaries.update_one({'summary_id':'visible'},{'$set':{'audience_user_ids':[]}})
  self.assertEqual(self.client.get(url+'/summary-reviews').json(),[])
  self.assertEqual(self.client.post(url+'/summaries/visible/review').status_code,404)
  self.db.zeo_memberships.update_one({'membership_id':'m1'},{'$set':{'status':'revoked'}})
  self.assertEqual(self.client.get(url+'/summary-reviews').status_code,404)
