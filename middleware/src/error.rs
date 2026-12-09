use thiserror::Error;

#[derive(Error, Debug)]
pub enum MiddlewareError {
    #[error("MQTT error: {0}")]
    Mqtt(#[from] rumqttc::ClientError),

    #[error("Modbus error: {0}")]
    Modbus(#[from] tokio_modbus::Error),

    #[error("Configuration error: {0}")]
    Config(String),

    #[error("Connection error: {0}")]
    Connection(String),
}

pub type Result<T> = std::result::Result<T, MiddlewareError>;