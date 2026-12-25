import unittest
from zeo_access import allows
class AccessTests(unittest.TestCase):
 def setUp(self):
  self.m=dict(user_id='u',child_id='c',organization_id='o',status='active',role='parent',scope='guardian')
  self.a=dict(user_id='u',child_id='c',organization_id='o',action='book')
 def test_child_and_organization_isolation(self):
  self.assertTrue(allows(self.m,**self.a))
  for k in ['user_id','child_id','organization_id']:
   self.assertFalse(allows(self.m,**{**self.a,k:'other'}))
 def test_pending_revoked_and_absent_denied(self):
  for status in ['pending','revoked','suspended']:
   self.assertFalse(allows({**self.m,'status':status},**self.a))
  self.assertFalse(allows(None,**self.a))
 def test_admin_has_no_automatic_child_access(self):
  for role in ['super_admin','clinic_admin','school_admin']:
   self.assertFalse(allows({**self.m,'role':role},**self.a))
 def test_teacher_scope_is_limited(self):
  m={**self.m,'role':'teacher','scope':'summaries'}
  self.assertTrue(allows(m,**{**self.a,'action':'read_summary'}))
  self.assertFalse(allows(m,**{**self.a,'action':'post_observation'}))
 def test_private_notes_and_prescribing(self):
  for role in ['therapist','special_educator']:
   m={**self.m,'role':role,'scope':'professional'}
   self.assertTrue(allows(m,**{**self.a,'action':'private_note'},author_user_id='u'))
   self.assertFalse(allows(m,**{**self.a,'action':'private_note'},author_user_id='other'))
   self.assertFalse(allows(m,**{**self.a,'action':'prescribe'}))

class ExpirationTests(unittest.TestCase):
 def test_expired_and_invalid_membership_denied(self):
  m=dict(user_id='u',child_id='c',organization_id='o',status='active',role='parent',scope='guardian')
  args=dict(user_id='u',child_id='c',organization_id='o',action='book')
  for expires in ['2000-01-01T00:00:00Z','invalid',123]:
   self.assertFalse(allows({**m,'expires_at':expires},**args))
  self.assertTrue(allows({**m,'expires_at':'2999-01-01T00:00:00Z'},**args))
