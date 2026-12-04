from modules.module_08_interaction_seeding.routes.seeding_routes import (
    router,
    seeding_router,
)
from modules.module_08_interaction_seeding.routes.post_fetch_routes import router as post_fetch_router
from modules.module_08_interaction_seeding.routes.run_routes import router as run_router
seeding_router.include_router(post_fetch_router)
seeding_router.include_router(run_router)
__all__ = [
    "router",
    "seeding_router",
]