'use strict';

// Additive log export: every call still writes to console exactly as before,
// and also emits an OTel LogRecord (trace/span correlation is attached
// automatically when called inside an active span's context) so Bluebox can
// pull the exact log text for a failing request.
const { logs, SeverityNumber } = require('@opentelemetry/api-logs');

const otelLogger = logs.getLogger('mock-gateway');

function logInfo(message, attributes) {
  console.log(message);
  otelLogger.emit({ severityText: 'INFO', severityNumber: SeverityNumber.INFO, body: message, attributes });
}

function logError(message, attributes) {
  console.error(message);
  otelLogger.emit({ severityText: 'ERROR', severityNumber: SeverityNumber.ERROR, body: message, attributes });
}

module.exports = { logInfo, logError };
