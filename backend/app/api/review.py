from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.rate_limit import ask_rate_limiter, review_rate_limiter
from ..db.session import get_db
from ..models.review import ReviewRequest
from ..models.review import ReviewResponse
from ..services.code_review.ai_reviewer import ask_about_review, ask_general_question
from ..services.code_review.reviewer import run_repository_review
from ..services.review_store import delete_review_result
from ..services.review_store import get_review_result
from ..services.review_store import list_review_results
from ..services.review_store import save_review_result

router = APIRouter(prefix="", tags=["review"])


@router.post("/review", response_model=ReviewResponse)
def review_repository(
    payload: ReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> ReviewResponse:
    review_rate_limiter.check(request)
    try:
        review = run_repository_review(
            repo_url=str(payload.repo_url),
            max_files=payload.max_files,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stored_review = save_review_result(review, db=db)
    return ReviewResponse(**stored_review)


class ChatMessage(BaseModel):
    role: str = Field(..., min_length=1, max_length=20)
    content: str = Field(..., min_length=1, max_length=8000)


class AskReviewRequest(BaseModel):
    question: str | None = Field(default=None, max_length=1000)
    messages: list[ChatMessage] | None = Field(default=None)


@router.post("/chat")
def general_ai_chat(
    payload: AskReviewRequest,
    request: Request,
) -> dict[str, Any]:
    ask_rate_limiter.check(request)
    msgs = [m.model_dump() for m in (payload.messages or [])]
    q = (payload.question or "").strip()
    if not q and msgs:
        q = msgs[-1]["content"].strip()
    if len(q) < 2:
        raise HTTPException(status_code=422, detail="Question must be at least 2 characters")
    return ask_general_question(q, messages=msgs)


@router.post("/review/{review_id}/ask")
def ask_review_assistant(
    review_id: str,
    payload: AskReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ask_rate_limiter.check(request)
    review = get_review_result(review_id, db=db)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")

    msgs = [m.model_dump() for m in (payload.messages or [])]
    q = (payload.question or "").strip()
    if not q and msgs:
        q = msgs[-1]["content"].strip()
    if len(q) < 2:
        raise HTTPException(status_code=422, detail="Question must be at least 2 characters")

    return ask_about_review(review, q, messages=msgs)


@router.get("/reviews")
@router.get("/review/list")
def list_reviews(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    search: str | None = Query(None),
    sort_by: str = Query("date_desc"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return list_review_results(
        db=db,
        skip=skip,
        limit=limit,
        search=search,
        sort_by=sort_by,
    )


@router.get("/review/{review_id}", response_model=ReviewResponse)
def get_review(
    review_id: str,
    db: Session = Depends(get_db),
) -> ReviewResponse:
    review = get_review_result(review_id, db=db)

    if review is None:
        raise HTTPException(status_code=404, detail="Review result not found")

    return ReviewResponse(**review)


@router.delete("/review/{review_id}")
def delete_review(
    review_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    deleted = delete_review_result(review_id, db=db)
    if not deleted:
        raise HTTPException(status_code=404, detail="Review not found or could not be deleted")
    return {"status": "success", "message": f"Review {review_id} deleted successfully"}
