"""Child access foundation; routes must supply trusted memberships on every request."""
from datetime import datetime, timezone

ROLE_ACTIONS = {
 'doctor': {'book','read_summary','post_observation','write_summary','private_note'},
 'child': {'child_view'},
 'parent': {'book','read_summary','post_observation','manage_circle'},
 'therapist': {'book','read_summary','post_observation','write_summary','private_note'},
 'special_educator': {'book','read_summary','post_observation','write_summary','private_note'},
 'teacher': {'read_summary','post_observation'},
 'caregiver': {'read_summary','post_observation'},
 'receptionist': {'book'},
}
SCOPE_ACTIONS = {
 'child': {'child_view'},
 'scheduling': {'book'}, 'summaries': {'read_summary'},
 'discussion': {'read_summary','post_observation'},
 'professional': {'book','read_summary','post_observation','write_summary','private_note'},
 'guardian': ROLE_ACTIONS['parent'],
}
def allows(membership, *, user_id, child_id, organization_id, action, author_user_id=None):
    """No admin bypass; private professional notes remain author-only.

    Membership must be server-loaded. Expiration is checked on every request.
    """
    if not membership or not all((user_id,child_id,organization_id)):
        return False
    if any(membership.get(k)!=v for k,v in [('user_id',user_id),('child_id',child_id),('organization_id',organization_id),('status','active')]):
        return False
    expires = membership.get('expires_at')
    if expires is not None:
        try:
            if isinstance(expires, str):
                expires = datetime.fromisoformat(expires.replace('Z', '+00:00'))
            if not isinstance(expires, datetime):
                return False
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= datetime.now(timezone.utc):
                return False
        except (ValueError, TypeError):
            return False
    if action not in ROLE_ACTIONS.get(membership.get('role'),set()) or action not in SCOPE_ACTIONS.get(membership.get('scope'),set()):
        return False
    return action!='private_note' or author_user_id==user_id
