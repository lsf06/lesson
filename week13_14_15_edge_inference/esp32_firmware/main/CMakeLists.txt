idf_component_register(SRCS "main.c" "inference.cpp"
                    INCLUDE_DIRS "."
                    EMBED_FILES "models/catdog_mobilenet_v2.espdl"
                    REQUIRES esp_wifi nvs_flash esp_http_client esp_event lwip json esp32_s3_eye driver esp_lcd esp32-camera esp_timer esp-dl)
