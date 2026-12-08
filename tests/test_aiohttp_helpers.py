import asyncio
from typing import Any, Optional
from unittest.mock import Mock, patch

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from aiohttp.web_exceptions import HTTPException, HTTPNotFound

import aiozipkin as az
from aiozipkin.aiohttp_helpers import middleware_maker


def test_basic_setup(tracer: az.Tracer) -> None:
    app = web.Application()
    az.setup(app, tracer)

    fetched_tracer = az.get_tracer(app)
    assert len(app.middlewares) == 1
    assert tracer is fetched_tracer


@pytest.mark.asyncio
async def test_middleware_with_default_transport(
    tracer: az.Tracer, fake_transport: Any
) -> None:
    app = web.Application()
    az.setup(app, tracer)

    async def handler(request: web.Request) -> web.StreamResponse:
        return web.Response(body=b"data")

    req = make_mocked_request("GET", "/aa", headers={"token": "x"}, app=app)
    assert req.match_info.route.resource is not None
    req.match_info.route.resource.canonical = "/{pid}"  # type: ignore[misc]

    middleware = middleware_maker()
    await middleware(req, handler)
    span = az.request_span(req)
    assert span
    assert len(fake_transport.records) == 1

    rec = fake_transport.records[0]
    assert rec.asdict()["tags"][az.HTTP_ROUTE] == "/{pid}"

    # noop span does not produce records
    headers = {"X-B3-Sampled": "0"}
    req_noop = make_mocked_request("GET", "/", headers=headers, app=app)
    await middleware(req_noop, handler)
    span = az.request_span(req_noop)
    assert span
    assert len(fake_transport.records) == 1


@pytest.mark.asyncio
async def test_middleware_with_not_skip_route(
    tracer: az.Tracer, fake_transport: Any
) -> None:
    async def handler(request: web.Request) -> web.StreamResponse:
        return web.Response(body=b"data")

    app = web.Application()
    skip_route = app.router.add_get("/", handler)
    az.setup(app, tracer)

    match_info = Mock()
    match_info.route = skip_route

    req = make_mocked_request("GET", "/", headers={"token": "x"}, app=app)
    req._match_info = match_info
    middleware = middleware_maker(skip_routes=[skip_route])
    await middleware(req, handler)

    assert len(fake_transport.records) == 0


valid_ips = [
    ("ipv4", "127.0.0.1", None),
    ("ipv4", "10.2.14.10", None),
    ("ipv4", "255.255.255.1", None),
    ("ipv6", "::1", None),
    ("ipv6", "2001:cdba:0000:0000::0000:3257:9652", "2001:cdba::3257:9652"),
    ("ipv6", "2001:cdba:0:0:0:0:3257:9652", "2001:cdba::3257:9652"),
    ("ipv6", "2001:cdba::3257:9652", None),
    ("ipv6", "fec0::", None),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("version,address_in,address_out", valid_ips)
async def test_middleware_with_valid_ip(
    tracer: az.Tracer, version: str, address_in: str, address_out: Optional[str]
) -> None:
    if address_out is None:
        address_out = address_in

    app = web.Application()
    az.setup(app, tracer)

    # Fake transport
    transp = Mock()
    transp.get_extra_info.return_value = (address_in, "0")

    async def handler(request: web.Request) -> web.StreamResponse:
        return web.Response(body=b"data")

    req = make_mocked_request(
        "GET", "/", headers={"token": "x"}, transport=transp, app=app
    )

    middleware = middleware_maker()
    with patch("aiozipkin.span.Span.remote_endpoint") as mocked_remote_ep:
        await middleware(req, handler)

        assert mocked_remote_ep.call_count == 1
        args, kwargs = mocked_remote_ep.call_args
        assert kwargs[version] == address_out


invalid_ips = [
    ("ipv4", "127.a.b.1"),
    ("ipv4", ".2.14.10"),
    ("ipv4", "256.255.255.1"),
    ("ipv4", "invalid"),
    ("ipv6", ":::"),
    ("ipv6", "10000:cdba:0000:0000:0000:0000:3257:9652"),
    ("ipv6", "2001:cdba:g:0:0:0:3257:9652"),
    ("ipv6", "2001:cdba::3257:9652:"),
    ("ipv6", "invalid"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("version,address", invalid_ips)
async def test_middleware_with_invalid_ip(
    tracer: az.Tracer, version: str, address: str
) -> None:
    app = web.Application()
    az.setup(app, tracer)

    # Fake transport
    transp = Mock()
    transp.get_extra_info.return_value = (address, "0")

    async def handler(request: web.Request) -> web.StreamResponse:
        return web.Response(body=b"data")

    req = make_mocked_request(
        "GET", "/", headers={"token": "x"}, transport=transp, app=app
    )

    middleware = middleware_maker()
    with patch("aiozipkin.span.Span.remote_endpoint") as mocked_remote_ep:
        await middleware(req, handler)
        assert mocked_remote_ep.call_count == 0


@pytest.mark.asyncio
async def test_middleware_with_handler_404(tracer: az.Tracer) -> None:
    app = web.Application()
    az.setup(app, tracer)

    async def handler(request: web.Request) -> web.StreamResponse:
        raise HTTPNotFound

    req = make_mocked_request("GET", "/", headers={"token": "x"}, app=app)

    middleware = middleware_maker()

    with pytest.raises(HTTPException):
        await middleware(req, handler)


@pytest.mark.asyncio
async def test_middleware_cleanup_app(tracer: az.Tracer) -> None:
    fut: asyncio.Future[None] = asyncio.Future()
    fut.set_result(None)
    with patch.object(tracer, "close", return_value=fut) as mocked_close:
        app = web.Application()
        az.setup(app, tracer)
        app.freeze()
        await app.cleanup()
        assert mocked_close.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("with_ids", [False, True])
@pytest.mark.parametrize(
    "b3,sample_rate,sampled,debug",
    [
        ("0", 1.0, False, False),
        ("1", 0.0, True, False),
        ("d", 0.0, True, True),
    ],
)
async def test_middleware_b3_sampling_state_only(
    fake_transport: Any,
    with_ids: bool,
    b3: str,
    sample_rate: float,
    sampled: bool,
    debug: bool,
) -> None:
    sampler = az.Sampler(sample_rate=sample_rate)
    tracer = az.Tracer(fake_transport, sampler, az.create_endpoint("test_service"))
    app = web.Application()
    az.setup(app, tracer)

    async def handler(request: web.Request) -> web.StreamResponse:
        return web.Response(body=b"data")

    headers = {"b3": b3}
    if with_ids:
        # b3 wins over a contradicting X-B3-Sampled, the X-B3 ids are kept
        headers["X-B3-TraceId"] = "6f9a20b5092fa5e144fd15cc31141cd4"
        headers["X-B3-SpanId"] = "41baf1be2fb9bfc5"
        headers["X-B3-Sampled"] = "0" if sampled else "1"
    req = make_mocked_request("GET", "/", headers=headers, app=app)
    middleware = middleware_maker()
    await middleware(req, handler)
    span = az.request_span(req)
    if with_ids:
        assert span.context.trace_id == headers["X-B3-TraceId"]
    assert span.context.sampled is sampled
    assert span.context.debug is debug
    assert len(fake_transport.records) == int(sampled)
