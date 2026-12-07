import time
from typing import Dict

import pytest

from aiozipkin.helpers import (
    TraceContext,
    filter_none,
    make_context,
    make_headers,
    make_single_header,
    make_timestamp,
)


@pytest.fixture
def trace_context() -> TraceContext:
    new_context = TraceContext(
        trace_id="6f9a20b5092fa5e144fd15cc31141cd4",
        parent_id=None,
        span_id="41baf1be2fb9bfc5",
        sampled=True,
        debug=False,
        shared=False,
    )
    return new_context


@pytest.fixture
def other_trace_context() -> TraceContext:
    context = TraceContext(
        trace_id="6f9a20b5092fa5e144fd15cc31141cd4",
        parent_id="05e3ac9a4f6e3b90",
        span_id="41baf1be2fb9bfc5",
        sampled=True,
        debug=True,
        shared=False,
    )
    return context


def test_make_headers(trace_context: TraceContext) -> None:
    headers = make_headers(trace_context)
    expected = {
        "X-B3-Flags": "0",
        "X-B3-Sampled": "1",
        "X-B3-SpanId": "41baf1be2fb9bfc5",
        "X-B3-TraceId": "6f9a20b5092fa5e144fd15cc31141cd4",
    }
    headers2 = trace_context.make_headers()
    assert headers == expected == headers2


def test_make_single_header(
    trace_context: TraceContext, other_trace_context: TraceContext
) -> None:
    headers = make_single_header(trace_context)
    expected = {"b3": "6f9a20b5092fa5e144fd15cc31141cd4-41baf1be2fb9bfc5-1"}
    headers2 = trace_context.make_single_header()
    assert headers == expected == headers2

    headers = make_single_header(other_trace_context)
    h = "6f9a20b5092fa5e144fd15cc31141cd4-41baf1be2fb9bfc5-d-05e3ac9a4f6e3b90"
    headers2 = other_trace_context.make_single_header()
    expected = {"b3": h}
    assert headers == expected == headers2

    new_context = trace_context._replace(debug=True, sampled=None)
    headers = make_single_header(new_context)
    expected = {"b3": "6f9a20b5092fa5e144fd15cc31141cd4-41baf1be2fb9bfc5-d"}
    assert headers == expected

    new_context = trace_context._replace(debug=False, sampled=None)
    headers = make_single_header(new_context)
    expected = {"b3": "6f9a20b5092fa5e144fd15cc31141cd4-41baf1be2fb9bfc5-0"}
    assert headers == expected


def test_make_context(trace_context: TraceContext) -> None:
    headers = make_headers(trace_context)
    context = make_context(headers)
    assert trace_context == context

    context = make_context({})
    assert context is None


def test_make_context_single_header(
    trace_context: TraceContext, other_trace_context: TraceContext
) -> None:
    headers = make_single_header(trace_context)
    context = make_context(headers)
    assert trace_context == context

    headers = make_single_header(other_trace_context)
    context = make_context(headers)
    assert other_trace_context == context

    headers = {"b3": "0"}
    context = make_context(headers)
    assert context is None

    headers = {"b3": "6f9a20b5092fa5e144fd15cc31141cd4"}
    context = make_context(headers)
    assert context is None


@pytest.mark.parametrize(
    "headers",
    [
        {
            "X-B3-TraceId": "not-hex-at-all",
            "X-B3-SpanId": "41baf1be2fb9bfc5",
        },
        {
            "X-B3-TraceId": "6f9a20b5092fa5e144fd15cc31141cd4",
            "X-B3-SpanId": "41baf1be2fb9bfc",
        },
        {
            "X-B3-TraceId": "00000000000000000000000000000000",
            "X-B3-SpanId": "41baf1be2fb9bfc5",
        },
        {
            "X-B3-TraceId": "6f9a20b5092fa5e144fd15cc31141cd4",
            "X-B3-SpanId": "0000000000000000",
        },
        {
            "X-B3-TraceId": "6f9a20b5092fa5e144fd15cc31141cd4",
            "X-B3-SpanId": "41baf1be2fb9bfc5",
            "X-B3-ParentSpanId": "garbage",
        },
        {"b3": "garbage-41baf1be2fb9bfc5"},
        {"b3": "6f9a20b5092fa5e144fd15cc31141cd4-41baf1be2fb9bfc5-1-garbage"},
    ],
)
def test_make_context_invalid_id(headers: Dict[str, str]) -> None:
    assert make_context(headers) is None


@pytest.mark.parametrize("length", [15, 16, 17, 31, 32, 33])
@pytest.mark.parametrize("single_header", [False, True])
def test_make_context_trace_id_length(length: int, single_header: bool) -> None:
    trace_id = ("6f9a20b5092fa5e144fd15cc31141cd4" * 2)[:length]
    span_id = "41baf1be2fb9bfc5"
    if single_header:
        headers = {"b3": f"{trace_id}-{span_id}"}
    else:
        headers = {"X-B3-TraceId": trace_id, "X-B3-SpanId": span_id}
    context = make_context(headers)
    if length in (16, 32):
        assert context is not None
        assert context.trace_id == trace_id
    else:
        assert context is None


def test_make_context_upper_case_id() -> None:
    headers = {
        "X-B3-TraceId": "6F9A20B5092FA5E144FD15CC31141CD4",
        "X-B3-SpanId": "41BAF1BE2FB9BFC5",
        "X-B3-ParentSpanId": "6B221D5BC9E6496C",
    }
    context = make_context(headers)
    assert context is not None
    assert context.trace_id == "6f9a20b5092fa5e144fd15cc31141cd4"
    assert context.span_id == "41baf1be2fb9bfc5"
    assert context.parent_id == "6b221d5bc9e6496c"


@pytest.mark.parametrize("parent_id", ["", "0000000000000000"])
def test_make_context_empty_or_zero_parent_id(parent_id: str) -> None:
    headers = {
        "X-B3-TraceId": "6f9a20b5092fa5e144fd15cc31141cd4",
        "X-B3-SpanId": "41baf1be2fb9bfc5",
        "X-B3-ParentSpanId": parent_id,
    }
    context = make_context(headers)
    assert context is not None
    assert context.parent_id == (parent_id or None)


def test_make_timestamp() -> None:
    ts = make_timestamp()
    assert len(str(ts)) == 16

    ts = make_timestamp(time.time())
    assert len(str(ts)) == 16


def test_filter_none() -> None:
    r = filter_none({"a": 1, "b": None})
    assert r == {"a": 1}

    r = filter_none({"a": 1, "b": None, "c": None}, keys=["a", "c"])
    assert r == {"a": 1, "b": None}

    r = filter_none({}, keys=["a", "c"])
    assert r == {}

    r = filter_none({"a": 1, "b": None, "c": {"c": None}}, keys=["a", "c"])
    assert r == {"a": 1, "b": None, "c": {"c": None}}
