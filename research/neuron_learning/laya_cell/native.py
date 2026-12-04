"""Existing native NDU and Plasticity ports; no Python surrogate acceptance."""
import json,subprocess
from pathlib import Path
from .integrity import ContractError,canonical,digest,sha_file
SOURCE_SHA='78fdb0cf8537e3a84fc6e0a849707559c80881e8'
class NativePorts:
 def __init__(self,path:Path,expected_sha256:str):
  self.path=path
  if sha_file(path)!=expected_sha256:raise ContractError('NATIVE_BINARY_IDENTITY_MISMATCH')
 def call(self,request):
  p=subprocess.run([str(self.path)],input=canonical(request),capture_output=True,timeout=30)
  if p.returncode:raise ContractError('NATIVE_REJECTED:'+p.stdout.decode(errors='replace')[:400])
  out=json.loads(p.stdout)
  if out.get('native_source_sha')!=SOURCE_SHA or out.get('authorization_effect')!='NONE':raise ContractError('NATIVE_SOURCE_OR_AUTHORITY_MISMATCH')
  return out
 def require_typed_utility(self):
  try:out=self.call({'op':'utility_capabilities'})
  except ContractError as error:raise ContractError('TYPED_NDU_BINARY_REQUIRED_BEFORE_TRAINING:'+str(error)) from error
  if (out.get('utility_protocol')!='heptatrader.typed-utility.v1'
      or out.get('utility_profiles')!=['NEGATIVE_MEAN_MULTICLASS_BRIER_V1','MEAN_REALIZED_NET_USD_DIV100_V1']):
   raise ContractError('TYPED_NDU_BINARY_REQUIRED_BEFORE_TRAINING')
  return out
 def predictive_utility(self,losses,rows,dataset_id,objective_id,*,output_profile='RAW_PRICE_SOFTMAX'):
  from .utility_measurement import brier_request
  request,measurement=brier_request(losses,rows,dataset_id,objective_id,output_profile=output_profile)
  result=self.typed_utility(request)
  return {**result,'measurement':measurement}
 def typed_utility(self,request):
  if request.get('op')!='typed_utility':raise ContractError('NDU_TYPED_UTILITY_REQUIRED')
  result=self.call(request)
  if (result.get('utility_profile')!=request['utility_profile']
      or result.get('measurement_digest')!=request['measurement_digest']):
   raise ContractError('NDU_MEASUREMENT_BINDING_MISMATCH')
  return result
 def proposal(self,*,cell,selected_id,dataset_id,utility_id,evaluation_id,gradient_receipt,generation):
  request={'op':'laya_proposal','base_id':cell.base_id,'selected_artifact_digest':selected_id,'generation':generation,'dataset_digest':dataset_id,'update_rule_digest':digest({'profile':cell.profile,'estimator':'SUPERVISED_CE_PLUS_AUX_TEACHER_KL'}),'modulator_digest':utility_id,'eligibility_digest':gradient_receipt,'evaluation_digest':evaluation_id,'layers':cell.native_parameter_rows()}
  out=self.call(request)
  if out.get('status')!='RequiresIndependentAcceptance' or out.get('selection_performed') is not False:raise ContractError('NATIVE_CANDIDATE_STATUS_MISMATCH')
  return out
