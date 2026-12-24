"""MCP server registry, discovery and safe tool import endpoints."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.domain.models import McpImportOptions, McpServer, McpServerCreate, Tool

router = APIRouter(prefix="/mcp", tags=["mcp"])


class McpImportRequest(BaseModel):
    options: McpImportOptions = Field(default_factory=McpImportOptions)
    selected: list[str] | None = None


@router.get("/servers", response_model=list[McpServer])
def list_servers(request: Request) -> list[McpServer]:
    return request.app.state.platform.mcp_service.list_servers()


@router.post("/servers", response_model=McpServer, status_code=201)
def create_server(payload: McpServerCreate, request: Request) -> McpServer:
    return request.app.state.platform.mcp_service.create_server(payload)


@router.delete("/servers/{server_id}")
def delete_server(server_id: str, request: Request) -> dict[str, Any]:
    request.app.state.platform.mcp_service.delete_server(server_id)
    return {"deleted": True, "id": server_id}


@router.post("/servers/{server_id}/discover")
async def discover_tools(server_id: str, request: Request) -> dict[str, Any]:
    return await request.app.state.platform.mcp_service.discover_tools(server_id)


@router.post("/servers/{server_id}/import-tools", response_model=list[Tool])
async def import_tools(
    server_id: str, payload: McpImportRequest, request: Request,
) -> list[Tool]:
    return await request.app.state.platform.mcp_service.import_tools(
        server_id, payload.options, payload.selected,
    )
