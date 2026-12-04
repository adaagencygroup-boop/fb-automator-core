__all__ = ["router"]
def __getattr__(name):
  if name == "router":
    from modules.module_12_post_engagement.router import router
    return router
  raise AttributeError(name)