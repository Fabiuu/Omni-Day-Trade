import importlib.util,json,math,os
import free_claude_code
from pathlib import Path
from decimal import Decimal
from fastapi.responses import JSONResponse
from free_claude_code.api.stream_frames import frame_data
from free_claude_code.core.failures import ExecutionFailure
root=Path(os.environ.get('FCC_COMPAT_ROOT', str(Path(free_claude_code.__file__).parent)))
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
h=load('free_claude_code.api.handlers.chat_candidate',root/'api/handlers/chat.py')
r=load('free_claude_code.core.chat_completions.response_candidate',root/'core/chat_completions/response.py')
payload=frame_data('data: {"usage":{"prompt_time":0.0000000000000000001234},"choices":[]}\n\n')
try:JSONResponse(content=payload)
except TypeError:print('original_decimal_failure_reproduced')
else:raise AssertionError('original did not fail')
body=h.DecimalJSONResponse(content=payload).body
assert json.loads(body,parse_float=Decimal)['usage']['prompt_time']==Decimal('0.0000000000000000001234')
assert json.loads(body)['usage']['prompt_time'] > 0
for x in (float('nan'),float('inf'),Decimal('NaN'),Decimal('Infinity')):
 try:h.DecimalJSONResponse(content={'bad':x})
 except (ValueError,OverflowError):pass
 else:raise AssertionError('nonfinite serialized')
print('decimal_precision_and_nonfinite_cases_ok')
def chunk(delta,finish=None,usage=False):
 d={'choices':[{'index':0,'delta':delta,'finish_reason':finish}]}
 if usage:d['usage']={'total_tokens':10}
 return d
relay=r.NativeChatRelay('kilo/cohere/north-mini-code:free')
relay.feed(chunk({'role':'assistant','content':'OK'}))
relay.feed(chunk({'role':'assistant','content':''},'stop'))
footer=frame_data(relay.feed(chunk({'role':'assistant','content':''},'stop',True)))
assert footer['choices']==[] and footer['usage']['total_tokens']==10
assert relay.finish()==['data: [DONE]\n\n']
relay=r.NativeChatRelay('kilo/model');terminal=chunk({},'stop');terminal['choices'][0]['native_finish_reason']='complete';relay.feed(terminal);native=chunk({'role':'assistant','content':''},'stop',True);native['choices'][0]['native_finish_reason']='complete';assert frame_data(relay.feed(native))['choices']==[]
for footer_model in ('cloudflare/@cf/meta/llama-3.2-3b-instruct',):
 relay=r.NativeChatRelay(footer_model);relay.feed(chunk({},'stop',True));assert frame_data(relay.feed(chunk({},'stop',True)))['choices']==[]
 for bad in (chunk({'content':'NEW'},'stop',True),chunk({},'length',True),chunk({},'stop',False)):
  guarded=r.NativeChatRelay(footer_model);guarded.feed(chunk({},'stop',True))
  try:guarded.feed(bad)
  except ExecutionFailure:pass
  else:raise AssertionError('invalid cloudflare footer allowed')
print('kilo_observed_footer_accepted')
bad_native=chunk({},'stop',True);bad_native['choices'][0]['native_finish_reason']='length'
invalid=[bad_native,chunk({'content':'NEW'},'stop',True),chunk({'tool_calls':[{'id':'x'}]},'stop',True),chunk({'role':'assistant'},'length',True),chunk({'role':'assistant'},'stop',False),chunk({'role':'system'},'stop',True)]
for item in invalid:
 relay=r.NativeChatRelay('kilo/cohere/north-mini-code:free');relay.feed(chunk({},'stop'))
 try:relay.feed(item)
 except ExecutionFailure:pass
 else:raise AssertionError('invalid after-finish accepted')
relay=r.NativeChatRelay('groq/model');relay.feed(chunk({},'stop'))
try:relay.feed(chunk({},'stop',True))
except ExecutionFailure:pass
else:raise AssertionError('compatibility leaked to another provider')
relay=r.NativeChatRelay('kilo/model')
try:relay.finish()
except ExecutionFailure:pass
else:raise AssertionError('incomplete stream accepted')
print('after_finish_content_tools_reason_provider_and_incomplete_guards_ok')
print('ALL_OFFLINE_COMPAT_CHECKS_PASSED')
