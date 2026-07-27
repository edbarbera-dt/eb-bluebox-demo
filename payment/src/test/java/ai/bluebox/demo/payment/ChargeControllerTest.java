package ai.bluebox.demo.payment;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ChargeControllerTest {

    private HttpServer gateway;

    private String startGateway(int status, String body) throws IOException {
        gateway = HttpServer.create(new InetSocketAddress(0), 0);
        gateway.createContext("/charge", exchange -> {
            byte[] payload = body.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, payload.length);
            try (OutputStream os = exchange.getResponseBody()) {
                os.write(payload);
            }
        });
        gateway.start();
        return "http://localhost:" + gateway.getAddress().getPort();
    }

    @AfterEach
    void tearDown() {
        if (gateway != null) {
            gateway.stop(0);
        }
    }

    @Test
    void gatewayPaymentRequiredIsMappedToClientFacing402() throws IOException {
        String url = startGateway(402, "{\"status\":\"declined\",\"reason\":\"duplicate_charge\"}");
        ChargeController controller = new ChargeController(url);

        ResponseEntity<Map<String, Object>> response =
                controller.charge(new ChargeRequest(1L, 2L, 3L, 42.0));

        assertEquals(HttpStatus.PAYMENT_REQUIRED, response.getStatusCode());
        assertEquals("declined", response.getBody().get("status"));
        assertEquals("card_declined", response.getBody().get("reason"));
    }

    @Test
    void gatewayServerErrorIsMappedTo502() throws IOException {
        String url = startGateway(500, "{\"status\":\"error\"}");
        ChargeController controller = new ChargeController(url);

        ResponseEntity<Map<String, Object>> response =
                controller.charge(new ChargeRequest(1L, 2L, 3L, 42.0));

        assertEquals(HttpStatus.BAD_GATEWAY, response.getStatusCode());
        assertEquals("failed", response.getBody().get("status"));
    }

    @Test
    void gatewaySuccessReturns201() throws IOException {
        String url = startGateway(200, "{\"status\":\"approved\",\"transaction_id\":\"txn_x\"}");
        ChargeController controller = new ChargeController(url);

        ResponseEntity<Map<String, Object>> response =
                controller.charge(new ChargeRequest(1L, 2L, 3L, 42.0));

        assertEquals(HttpStatus.CREATED, response.getStatusCode());
        assertEquals("charged", response.getBody().get("status"));
    }
}
