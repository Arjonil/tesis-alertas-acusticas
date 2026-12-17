idf_component_register(
    SRCS "main.c" "acustica.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_driver_i2s esp_wifi esp_netif esp_event esp_http_client esp_hw_support nvs_flash
)
