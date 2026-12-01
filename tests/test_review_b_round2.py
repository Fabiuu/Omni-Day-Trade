import asyncio,json
import pytest
from engine.ops.backup_schedule import due_for_daily
from engine.ops.demo_guard import guard_deriv_client,RealModeBlocked
from engine.jobs.paper_calibration_cycle import _context_evidence

@pytest.mark.parametrize('day',['9999','tomorrow','2026-99-99','2027-01-01'])
def test_bad_or_future_day_marker_never_silently_skips(tmp_path,day):
 p=tmp_path/'marker';p.write_text(json.dumps({'version':1,'day':day}))
 with pytest.raises(ValueError):due_for_daily(p,now=1794090000)

@pytest.mark.parametrize('evidence',[None,[],{'accepted':None},{'accepted':[None]}])
def test_bad_context_is_unavailable_not_crash(tmp_path,evidence):
 p=tmp_path/'context';p.write_text(json.dumps({'schema':'omnidayt.metric_context.v1','evidence':evidence}))
 assert _context_evidence({'XYZ1':p},1794090000)['XYZ1']['status']=='indisponivel'

def test_context_bad_digest_not_accepted(tmp_path):
 p=tmp_path/'context';p.write_text(json.dumps({'schema':'omnidayt.metric_context.v1','evidence':{'accepted':[]},'digest':'fake','valid_until':1794090000}))
 assert _context_evidence({'XYZ1':p},1794090000)['XYZ1']['status']=='indisponivel'

def test_trade_without_verified_virtual_account_blocked():
 class Client:
  async def call(self,request):return {'REAL trade sent':True}
 with pytest.raises(RealModeBlocked):
  c=guard_deriv_client(Client(),environment='demo')
  asyncio.run(c.call({'buy':'x'}))

def test_direct_method_never_passes_through_guard():
 class Client:
  def buy(self,*a):return {'bypass':True}
  async def call(self,r):return r
 c=guard_deriv_client(Client(),environment='demo',loginid='VRTC123456')
 with pytest.raises((RealModeBlocked,AttributeError)):c.buy('real')

def test_guard_cannot_switch_underlying_to_real_via_authorize():
 class Client:
  async def call(self,request):return {'sent_to_underlying':True}
 c=guard_deriv_client(Client(),environment='demo',loginid='VRTC123456')
 with pytest.raises(RealModeBlocked):asyncio.run(c.call({'authorize':'real-token-fixture'}))

def test_guard_no_unknown_method_passthrough():
 class Client:
  def send_json(self,*a):return {'bypass':True}
  async def call(self,r):return r
 c=guard_deriv_client(Client(),environment='demo',loginid='VRTC123456')
 with pytest.raises((RealModeBlocked,AttributeError)):c.send_json({'buy':'real'})

def test_context_nonascii_digest_unavailable(tmp_path):
 p=tmp_path/'context';p.write_text(json.dumps({'schema':'omnidayt.metric_context.v1','digest':'é'*64}))
 assert _context_evidence({'XYZ1':p},1794090000)['XYZ1']['status']=='indisponivel'
