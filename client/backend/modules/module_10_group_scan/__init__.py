__all__ = ["router"]
def __getattr__(name):
  if name == "router":
    from modules.module_10_group_scan.router import router
    return router
  raise AttributeError(name)