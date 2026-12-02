"""Compatibility wrapper for CourseWorks (Canvas LMS) client."""
from src.services.courseworks_client import CourseWorksClient as CanvasClient
from src.services.courseworks_client import CourseWorksClient

__all__ = ["CourseWorksClient", "CanvasClient"]
