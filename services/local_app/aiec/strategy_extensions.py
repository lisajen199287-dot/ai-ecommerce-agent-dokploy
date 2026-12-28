"""Finite strategy extensions for API job/artifact guards; no caller dispatch."""
from .launch_routes import register_launch_routes
from .harvest_routes import register_harvest_routes
from .repurchase_routes import register_repurchase_routes
from .winback_routes import register_winback_routes

class StrategyExtensions:
 def __init__(self,app,http):
  launch=register_launch_routes(app,http);harvest=register_harvest_routes(app,http);repurchase=register_repurchase_routes(app,http);winback=register_winback_routes(app,http);app.state.winback=winback;app.state.launch=launch;app.state.harvest=harvest;app.state.repurchase=repurchase;self.libs={'planLaunch':launch,'planHarvest':harvest,'planRepurchase':repurchase,'planWinback':winback};app.state.strategies=self
 def guard_job(self,db,actor,w,job):
  lib=self.libs.get(job['operation_id'])
  if lib:lib.guard_job(db,actor,w,job)
 def artifact_access(self,db,actor,w,value):
  for lib in self.libs.values():lib.artifact_access(db,actor,w,value)
