package ai.bluebox.demo.payment;

public record ChargeRequest(
        Long booking_id,
        Long event_id,
        Long seat_id,
        Double amount
) {
}
