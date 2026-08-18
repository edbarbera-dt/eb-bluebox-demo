package ai.bluebox.demo.payment;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;

import java.util.Map;

@RestController
public class ChargeController {

    private final RestClient gateway;

    public ChargeController(@Value("${mock.gateway.url}") String mockGatewayUrl) {
        this.gateway = RestClient.create(mockGatewayUrl);
    }

    @GetMapping("/healthz")
    public Map<String, String> health() {
        return Map.of("status", "ok");
    }

    @PostMapping("/charges")
    public ResponseEntity<Map<String, Object>> charge(@RequestBody ChargeRequest req) {
        String idempotencyKey = req.event_id() + ":" + req.seat_id();

        try {
            Map<?, ?> gatewayResult = gateway.post()
                    .uri("/charge")
                    .header("Idempotency-Key", idempotencyKey)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(Map.of("amount", req.amount(), "booking_id", req.booking_id()))
                    .retrieve()
                    .body(Map.class);

            return ResponseEntity.status(HttpStatus.CREATED).body(Map.of(
                    "status", "charged",
                    "booking_id", req.booking_id(),
                    "gateway", gatewayResult
            ));
        } catch (RestClientResponseException e) {
            // A 402 from the gateway is an expected business outcome (card declined /
            // duplicate charge), not a server error. Surface it as a 402 so it is not
            // counted as a failed request. Any other non-2xx / transport error is a
            // genuine gateway problem and stays a 502.
            if (e.getStatusCode() == HttpStatus.PAYMENT_REQUIRED) {
                return ResponseEntity.status(HttpStatus.PAYMENT_REQUIRED).body(Map.of(
                        "status", "declined",
                        "booking_id", req.booking_id(),
                        "reason", "card_declined"
                ));
            }

            return ResponseEntity.status(HttpStatus.BAD_GATEWAY).body(Map.of(
                    "status", "failed",
                    "booking_id", req.booking_id(),
                    "reason", "gateway_error"
            ));
        }
    }
}
