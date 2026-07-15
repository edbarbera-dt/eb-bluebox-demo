'use strict';

// Loaded via `node --require ./instrumentation.js` before the app so every
// module (express, http, axios) gets instrumented from first import.
// Reads OTEL_SERVICE_NAME / OTEL_EXPORTER_OTLP_* / OTEL_RESOURCE_ATTRIBUTES
// from env — no endpoint/token literals here.
const { NodeSDK } = require('@opentelemetry/sdk-node');
const { getNodeAutoInstrumentations } = require('@opentelemetry/auto-instrumentations-node');
const { OTLPTraceExporter } = require('@opentelemetry/exporter-trace-otlp-http');
const { OTLPMetricExporter } = require('@opentelemetry/exporter-metrics-otlp-http');
const { OTLPLogExporter } = require('@opentelemetry/exporter-logs-otlp-http');
const { PeriodicExportingMetricReader } = require('@opentelemetry/sdk-metrics');
const { BatchLogRecordProcessor } = require('@opentelemetry/sdk-logs');

const sdk = new NodeSDK({
  traceExporter: new OTLPTraceExporter(),
  metricReader: new PeriodicExportingMetricReader({
    exporter: new OTLPMetricExporter(),
  }),
  logRecordProcessors: [new BatchLogRecordProcessor(new OTLPLogExporter())],
  instrumentations: [getNodeAutoInstrumentations()],
});

sdk.start();

for (const sig of ['SIGTERM', 'SIGINT']) {
  process.on(sig, () => sdk.shutdown().finally(() => process.exit(0)));
}
