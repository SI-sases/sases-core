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
    var controller = null;

    function send(requestEnvelope, options) {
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

      if (typeof opts.onEvent === 'function') {
        var onEvent = opts.onEvent;
        promise = promise.then(function (result) {
          try {
            onEvent({ type: 'result', data: result });
          } catch (e) {
            // 回调异常不影响结果返回
          }
          return result;
        });
      }

      return promise;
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
      streaming: false,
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
