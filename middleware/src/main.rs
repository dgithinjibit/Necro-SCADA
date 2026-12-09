mod config;
mod error;
mod mqtt_client;
mod modbus_client;

use tokio::sync::mpsc;
use tracing::{info, error};
use tracing_subscriber;

use crate::config::Config;
use crate::mqtt_client::MqttBridge;
use crate::modbus_client::ModbusBridge;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    // Initialize logging
    tracing_subscriber::fmt::init();
    
    info!("🔋 Necro-SCADA Middleware Bridge starting...");

    // Load configuration
    let config = Config::default_config();
    info!("Configuration loaded");

    // Initialize bridges
    let mqtt_bridge = MqttBridge::new(config.clone()).await?;
    let mut modbus_bridge = ModbusBridge::new(config.clone()).await?;

    // Channel for MQTT messages
    let (tx, mut rx) = mpsc::channel::<i16>(100);

    // Spawn MQTT listener task
    let mqtt_client = mqtt_bridge.get_client();
    let mqtt_config = config.clone();
    tokio::spawn(async move {
        // This would handle incoming MQTT messages
        // For simplicity, we'll simulate it in the main loop
        info!("MQTT listener spawned");
    });

    // Main loop: Read from PLC, publish to MQTT, listen for AI commands
    let mut interval = tokio::time::interval(tokio::time::Duration::from_secs(1));

    info!("🚀 Middleware bridge running. Press Ctrl+C to stop.");

    loop {
        tokio::select! {
            _ = interval.tick() => {
                // Read battery temperature from PLC
                match modbus_bridge.read_battery_temp().await {
                    Ok(temp) => {
                        info!("Battery temp: {} ({}°C)", temp, temp as f32 / 10.0);
                        
                        // Publish to MQTT for AI consumption
                        if let Err(e) = mqtt_bridge.publish_sensor_data(temp).await {
                            error!("Failed to publish sensor data: {}", e);
                        }
                    }
                    Err(e) => error!("Failed to read battery temp: {}", e),
                }
            }

            // Listen for AI setpoint commands (simulated)
            Some(setpoint) = rx.recv() => {
                info!("Received AI setpoint: {} ({}A)", setpoint, setpoint as f32 / 10.0);
                
                if let Err(e) = modbus_bridge.write_ai_target_current(setpoint).await {
                    error!("Failed to write AI target: {}", e);
                }
            }
        }
    }
}