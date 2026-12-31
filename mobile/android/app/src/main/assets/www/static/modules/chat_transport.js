(function (global) {
  'use strict';

  function makeAbortError() {
    if (typeof DOMException === 'function') {
      return new DOMException('Aborted', 'AbortError');
    }
    var err = new Error('Aborted');
    err.name = 'AbortError';
    return err;
  }

  function isRetryableError(err) {
    if (!err) return false;
    var status = err.status;
    if (typeof status === 'number') {
      return status === 0 || status === 429 || (status >= 500 && status <= 599);
    }
    // 无 status 视为网络错误
    return true;
  }

  function parseSSEBlock(block) {
    var data = [];
    String(block || '').split(/\r?\n/).forEach(function (line) {
      if (line.indexOf('data:') === 0) data.push(line.slice(5).replace(/^\s+/, ''));
    });
    if (!data.length) return null;
    try {
      return JSON.parse(data.join('\n'));
    } catch (e) {
      return null;
    }
  }

  function createIntentTransport(config) {
    var cfg = config || {};
    var graphUid = cfg.graphUid;
    var api = cfg.api;

    if (typeof graphUid !== 'string' || graphUid.trim() === '') {
      throw new TypeError('createIntentTransport: graphUid must be a non-empty string');
    }
    if (typeof api !== 'function') {
      throw new TypeError('createIntentTransport: api must be a function');
    }

    var endpoint = (typeof cfg.endpoint === 'string' && cfg.endpoint)
      ? cfg.endpoint
      : '/node-graphs/' + encodeURIComponent(graphUid) + '/intent';
    var streamEndpoint = (typeof cfg.streamEndpoint === 'string' && cfg.streamEndpoint)
      ? cfg.streamEndpoint
      : '';
    var authToken = typeof cfg.token === 'string' ? cfg.token : '';
    var fetchImpl = (typeof cfg.fetchImpl === 'function') ? cfg.fetchImpl
      : (typeof fetch === 'function' ? fetch : null);
    var controller = null;

    function emit(opts, event) {
      if (!opts || typeof opts.onEvent !== 'function') return;
      try {
        opts.onEvent(event);
      } catch (e) {
        // 回调异常不影响结果返回
      }
    }

    function sendSync(requestEnvelope, options) {
      var opts = options || {};
      if (opts.signal && opts.signal.aborted) {
        return Promise.reject(makeAbortError());
      }
      controller = new AbortController();
      var signal = controller.signal;

      var promise;
      try {
        promise = Promise.resolve(
          api('POST', endpoint, requestEnvelope, { signal: signal })
        );
      } catch (err) {
        promise = Promise.reject(err);
      }

      promise = promise.then(function (result) {
        emit(opts, { type: 'result', data: result });
        return result;
      });
      return promise;
    }

    function readStream(response, opts) {
      var reader = response.body.getReader();
      var decoder = typeof TextDecoder === 'function' ? new TextDecoder() : null;
      var buffer = '';
      var finalResult;
      var hasFinal = false;

      function consume(block) {
        var evt = parseSSEBlock(block);
        if (!evt) return;
        if (evt.type === 'error') {
          throw new Error(evt.error || '流式请求失败');
        }
        if (evt.type === 'status') {
          emit(opts, { type: 'status', data: evt });
        }
        if (evt.type === 'trace') {
          emit(opts, { type: 'trace', data: evt });
        }
        if (evt.type === 'result') {
          finalResult = evt.data;
          hasFinal = true;
          emit(opts, { type: 'result', data: evt.data });
        }
      }

      function pump() {
        return reader.read().then(function (chunk) {
          if (chunk.done) {
            if (hasFinal) return finalResult;
            throw new Error('流式响应未返回结果');
          }
          buffer += decoder ? decoder.decode(chunk.value, { stream: true }) : String(chunk.value || '');
          buffer = buffer.replace(/\r\n/g, '\n');
          var idx;
          while ((idx = buffer.indexOf('\n\n')) >= 0) {
            var block = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 2);
            consume(block);
            if (hasFinal) {
              try { reader.cancel(); } catch (e) {}
              return finalResult;
            }
          }
          return pump();
        });
      }

      return pump();
    }

    function sendStream(requestEnvelope, options) {
      var opts = options || {};
      if (opts.signal && opts.signal.aborted) {
        return Promise.reject(makeAbortError());
      }
      controller = new AbortController();
      var signal = controller.signal;
      var headers = { 'Content-Type': 'application/json' };
      if (authToken) headers.Authorization = 'Bearer ' + authToken;

      return Promise.resolve(fetchImpl(streamEndpoint, {
        method: 'POST',
        headers: headers,
        body: JSON.stringify(requestEnvelope),
        signal: signal
      })).then(function (response) {
        // A deployment without the stream route falls back to the battle-tested
        // request/response endpoint.  Do not fall back after a network/stream
        // failure: the graph may already have been applied.
        if (response.status === 404 || response.status === 405 || !response.body ||
            typeof response.body.getReader !== 'function') {
          return sendSync(requestEnvelope, opts);
        }
        if (!response.ok) {
          return response.text().then(function (text) {
            throw new Error(text || ('HTTP ' + response.status));
          });
        }
        return readStream(response, opts);
      });
    }

    function send(requestEnvelope, options) {
      var opts = options || {};
      if (streamEndpoint && fetchImpl) return sendStream(requestEnvelope, opts);
      return sendSync(requestEnvelope, opts);
    }

    function retry(requestEnvelope, options) {
      var opts = options || {};
      var attempt = 0;

      function run() {
        attempt += 1;
        return send(requestEnvelope, opts).catch(function (err) {
          if (attempt < 2 && isRetryableError(err)) {
            return run();
          }
          throw err;
        });
      }

      return run();
    }

    function cancel() {
      if (controller) {
        try {
          controller.abort();
        } catch (e) {
          // ignore
        }
        controller = null;
      }
    }

    var capabilities = {
      streaming: !!(streamEndpoint && fetchImpl),
      attachments: true,
      references: true,
      retry: true
    };

    return {
      send: send,
      retry: retry,
      cancel: cancel,
      capabilities: capabilities
    };
  }

  global.SASESChatTransport = { createIntentTransport: createIntentTransport };
})(typeof window !== 'undefined' ? window : this);
