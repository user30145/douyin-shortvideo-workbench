import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.generation import (
    ProjectSaveRequest,
    ReviewSaveRequest,
    delete_project,
    get_approved_project,
    get_review,
    list_projects,
    save_project,
    save_review,
)
from app.db.session import Base
import app.models  # noqa: F401


class WritingPersistenceTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.account_id = "account-test"
        self.project_id = "project-test"
        self.project = {
            "projectId": self.project_id,
            "updatedAt": "2026-08-26T08:00:00",
            "title": "数据库测试项目",
            "idea": "一个用于验证本地保存和审核快照的完整测试故事。",
            "genre": "都市情感",
            "ending": "事件收束",
            "targetDuration": 30,
            "synopsis": "这是一个用于验证审核流程的完整故事梗概，人物从发现异常证据开始追查，在冲突升级后确认事实，最终完成选择并承担结果，确保因果、人物和结局都可以被审核。",
            "characters": [],
            "shots": [
                {
                    "id": f"shot-{index}",
                    "duration": duration,
                    "scene": "测试场景",
                    "storyFunction": stage,
                    "visual": "人物和关键证据同时出现在画面中",
                    "action": "人物拿起证据并完成当前剧情动作",
                    "expression": "表情随剧情逐步发生变化",
                    "speaker": "",
                    "dialogue": "",
                    "sound": "环境声持续",
                }
                for index, (duration, stage) in enumerate(
                    [
                        (3, "开场钩子"),
                        (5, "人物与目标"),
                        (5, "冲突建立"),
                        (5, "冲突升级"),
                        (5, "信息揭示"),
                        (7, "结果兑现"),
                    ],
                    1,
                )
            ],
        }

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_save_review_snapshot_delete_and_tombstone(self):
        saved = save_project(
            self.project_id,
            ProjectSaveRequest(account_id=self.account_id, project=self.project),
            self.db,
        )
        self.assertEqual(saved["title"], "数据库测试项目")
        self.assertEqual(len(list_projects(self.account_id, self.db)), 1)

        review = save_review(
            self.project_id,
            ReviewSaveRequest(
                account_id=self.account_id,
                project_id=self.project_id,
                logic_confirmed=True,
                risk_confirmed=True,
                wording_confirmed=True,
                note="可以定稿",
                decision="approved",
            ),
            self.db,
        )
        self.assertTrue(review["hasApprovedSnapshot"])
        self.assertEqual(get_review(self.project_id, self.account_id, self.db)["decision"], "approved")
        self.assertEqual(get_approved_project(self.project_id, self.account_id, self.db)["title"], "数据库测试项目")

        changed = save_review(
            self.project_id,
            ReviewSaveRequest(account_id=self.account_id, project_id=self.project_id, decision="changes"),
            self.db,
        )
        self.assertTrue(changed["hasApprovedSnapshot"])

        response = delete_project(self.project_id, self.account_id, self.db)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(list_projects(self.account_id, self.db), [])
        with self.assertRaises(HTTPException) as context:
            save_project(
                self.project_id,
                ProjectSaveRequest(account_id=self.account_id, project=self.project),
                self.db,
            )
        self.assertEqual(context.exception.status_code, 410)

    def test_approval_rejects_unconfirmed_or_incomplete_project(self):
        save_project(
            self.project_id,
            ProjectSaveRequest(account_id=self.account_id, project=self.project),
            self.db,
        )
        with self.assertRaises(HTTPException) as unconfirmed:
            save_review(
                self.project_id,
                ReviewSaveRequest(account_id=self.account_id, project_id=self.project_id, decision="approved"),
                self.db,
            )
        self.assertEqual(unconfirmed.exception.status_code, 409)

        invalid = {**self.project, "shots": []}
        save_project(
            self.project_id,
            ProjectSaveRequest(account_id=self.account_id, project=invalid),
            self.db,
        )
        with self.assertRaises(HTTPException) as incomplete:
            save_review(
                self.project_id,
                ReviewSaveRequest(
                    account_id=self.account_id,
                    project_id=self.project_id,
                    logic_confirmed=True,
                    risk_confirmed=True,
                    wording_confirmed=True,
                    decision="approved",
                ),
                self.db,
            )
        self.assertEqual(incomplete.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
