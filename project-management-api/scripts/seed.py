"""Seed the database with demo data.

Run with:  python -m scripts.seed
Idempotent: if the DEMO project already exists, the script exits without changes.
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.models.comment import Comment
from app.models.issue import Issue
from app.models.project import Project
from app.models.sprint import (
    SPRINT_ACTIVE,
    SPRINT_COMPLETED,
    Sprint,
)
from app.models.user import User
from app.models.watcher import Watcher
from app.services.activity_service import ActivityService
from app.services.workflow_setup import create_default_workflow


async def seed() -> None:
    async with AsyncSessionLocal() as db:
        existing = await db.execute(select(Project).where(Project.key == "DEMO"))
        if existing.scalar_one_or_none() is not None:
            print("DEMO project already exists; skipping seed.")
            return

        # --- users ---------------------------------------------------------
        users = [
            User(
                email="alice@example.com",
                display_name="Alice Johnson",
                hashed_password=hash_password("password123"),
            ),
            User(
                email="bob@example.com",
                display_name="Bob Chen",
                hashed_password=hash_password("password123"),
            ),
            User(
                email="carol@example.com",
                display_name="Carol Smith",
                hashed_password=hash_password("password123"),
            ),
        ]
        db.add_all(users)
        await db.flush()
        alice, bob, carol = users

        # --- project + workflow -------------------------------------------
        project = Project(
            key="DEMO",
            name="Demo Project",
            description="A sample project to explore the API.",
            owner_id=alice.id,
        )
        db.add(project)
        await db.flush()

        statuses = await create_default_workflow(db, project.id)
        todo, in_progress, in_review, done = statuses
        status_by_name = {s.name: s for s in statuses}

        # --- sprints -------------------------------------------------------
        today = date.today()
        completed_sprint = Sprint(
            project_id=project.id,
            name="Sprint 1",
            goal="Project bootstrap & auth",
            start_date=today - timedelta(days=28),
            end_date=today - timedelta(days=14),
            status=SPRINT_COMPLETED,
            velocity=13,
        )
        active_sprint = Sprint(
            project_id=project.id,
            name="Sprint 2",
            goal="Core issue & board features",
            start_date=today - timedelta(days=7),
            end_date=today + timedelta(days=7),
            status=SPRINT_ACTIVE,
            velocity=0,
        )
        db.add_all([completed_sprint, active_sprint])
        await db.flush()

        # --- issues --------------------------------------------------------
        # (type, title, status, priority, points, assignee, sprint)
        epic = Issue(
            issue_key="DEMO-1",
            project_id=project.id,
            type="epic",
            title="User Management & Authentication",
            description="Epic covering signup, login and JWT auth.",
            status_id=in_progress.id,
            priority="high",
            reporter_id=alice.id,
            assignee_id=alice.id,
            story_points=None,
            labels=["auth"],
            sprint_id=active_sprint.id,
            version=1,
        )
        db.add(epic)
        await db.flush()

        issue_specs = [
            ("story", "Add OAuth 2.0 login flow", in_review, "high", 5, bob, active_sprint, epic.id, ["auth", "backend"]),
            ("story", "Email + password registration", done, "medium", 3, alice, completed_sprint, epic.id, ["auth"]),
            ("task", "Set up CI pipeline", done, "medium", 2, carol, completed_sprint, None, ["devops"]),
            ("task", "Configure PostgreSQL connection pool", done, "low", 3, bob, completed_sprint, None, ["backend"]),
            ("bug", "Login fails on expired token", in_progress, "highest", 2, bob, active_sprint, None, ["bug", "auth"]),
            ("story", "Board drag-and-drop API", todo, "high", 8, carol, active_sprint, None, ["backend"]),
            ("task", "Write API documentation", todo, "low", 2, alice, active_sprint, None, ["docs"]),
            ("bug", "Search ignores comment text", in_progress, "medium", 3, carol, active_sprint, None, ["bug", "search"]),
            ("subtask", "Add tsvector trigger", done, "medium", 1, bob, completed_sprint, None, ["search", "backend"]),
        ]

        counter = 2
        created_issues = [epic]
        for type_, title, status_obj, priority, points, assignee, sprint, parent, labels in issue_specs:
            issue = Issue(
                issue_key=f"DEMO-{counter}",
                project_id=project.id,
                type=type_,
                title=title,
                description=f"{title}. Detailed description for {title.lower()}.",
                status_id=status_obj.id,
                priority=priority,
                reporter_id=alice.id,
                assignee_id=assignee.id,
                sprint_id=sprint.id if sprint else None,
                parent_id=parent,
                story_points=points,
                labels=labels,
                version=1,
            )
            db.add(issue)
            created_issues.append(issue)
            counter += 1
        await db.flush()
        project.issue_counter = counter - 1

        # --- watchers ------------------------------------------------------
        for issue in created_issues:
            db.add(Watcher(issue_id=issue.id, user_id=issue.reporter_id))
            if issue.assignee_id and issue.assignee_id != issue.reporter_id:
                db.add(Watcher(issue_id=issue.id, user_id=issue.assignee_id))

        # --- comments ------------------------------------------------------
        oauth_issue = created_issues[1]
        c1 = Comment(
            issue_id=oauth_issue.id,
            author_id=alice.id,
            content=f"@{bob.id} can you review the OAuth flow once it's ready?",
            mentions=[bob.id],
        )
        db.add(c1)
        await db.flush()
        db.add(
            Comment(
                issue_id=oauth_issue.id,
                author_id=bob.id,
                content="Sure, I'll review the redirect handling today.",
                parent_id=c1.id,
            )
        )

        # --- activity ------------------------------------------------------
        activity = ActivityService(db)
        await activity.log(
            project_id=project.id,
            user_id=alice.id,
            event_type="project_created",
            new_value={"key": "DEMO", "name": "Demo Project"},
        )
        for issue in created_issues:
            await activity.log(
                project_id=project.id,
                issue_id=issue.id,
                user_id=issue.reporter_id,
                event_type="issue_created",
                new_value={"issue_key": issue.issue_key, "title": issue.title},
            )

        await db.commit()
        print("Seed complete.")
        print("Users (password: password123):")
        for u in users:
            print(f"  - {u.email}")
        print("Project: DEMO  |  Sprints: Sprint 1 (completed), Sprint 2 (active)")
        print(f"Issues created: {len(created_issues)}")


if __name__ == "__main__":
    asyncio.run(seed())
