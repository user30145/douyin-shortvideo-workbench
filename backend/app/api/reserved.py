from fastapi import APIRouter

router = APIRouter(tags=["reserved"])
def reserved(): return {"implemented": False, "message": "Reserved for future version"}
router.add_api_route("/accounts/collect", reserved, methods=["POST"])
router.add_api_route("/works", reserved, methods=["GET"])
router.add_api_route("/works/{work_id}", reserved, methods=["GET"])
router.add_api_route("/analysis/run", reserved, methods=["POST"])
router.add_api_route("/review/run", reserved, methods=["POST"])
