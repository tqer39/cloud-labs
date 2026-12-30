run "secret_is_stored_as_sensitive" {
  assert {
    condition     = nonsensitive(output.dummy_secret) == "dummy-not-a-real-secret"
    error_message = "機密に見立てた値が state に入らない"
  }
}
