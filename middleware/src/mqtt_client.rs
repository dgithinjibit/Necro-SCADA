use rumqttc::{AsyncClient, MqttOptions, QoS};
use std::time::Duration;
use tokio::sync::mpsc;
use tracing::{info, error};

use crate::config::Config;
use crate::error::Result;

pub struct MqttBridge {
    client: AsyncClient,
    config: Config,
}

impl MqttBridge {
    pub async fn new(config: Config) -> Result<Self> {
        let mut mqttoptions = MqttOptions::new(
            &config.mqtt.client_id,
            &config.mqtt.broker_host,
            config.mqtt.broker_port,
        );
        mqttoptions.set_keep_alive(Duration::from_secs(5));

        let (client, mut eventloop) = AsyncClient::new(mqttoptions, 10);

        // Subscribe to AI setpoint topic
        client
            .subscribe(&config.mqtt.topics.setpoint, QoS::AtLeastOnce)
            .await?;

        info!("Connected to MQTT broker at {}:{}", 
            config.mqtt.broker_host, config.mqtt.broker_port);

        Ok(Self { client, config })
    }

    pub async fn publish_sensor_data(&self, temp: i16) -> Result<()> {
        let topic = format!("{}/temp", self.config.mqtt.topics.sensors);
        let payload = serde_json::json!({
            "temperature": temp,
            "timestamp": chrono::Utc::now().timestamp()
        });

        self.client
            .publish(&topic, QoS::AtLeastOnce, false, payload.to_string())
            .await?;

        Ok(())
    }

    pub fn get_client(&self) -> AsyncClient {
        self.client.clone()
    }
}