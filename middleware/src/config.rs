use serde::Deserialize;

#[derive(Debug, Deserialize, Clone)]
pub struct Config {
    pub mqtt: MqttConfig,
    pub modbus: ModbusConfig,
    pub plc: PlcConfig,
}

#[derive(Debug, Deserialize, Clone)]
pub struct MqttConfig {
    pub broker_host: String,
    pub broker_port: u16,
    pub client_id: String,
    pub topics: TopicsConfig,
}

#[derive(Debug, Deserialize, Clone)]
pub struct TopicsConfig {
    pub setpoint: String,
    pub sensors: String,
}

#[derive(Debug, Deserialize, Clone)]
pub struct ModbusConfig {
    pub host: String,
    pub port: u16,
}

#[derive(Debug, Deserialize, Clone)]
pub struct PlcConfig {
    pub registers: RegisterConfig,
}

#[derive(Debug, Deserialize, Clone)]
pub struct RegisterConfig {
    pub ai_target_current: u16,
    pub actual_current: u16,
    pub battery_temp: u16,
}

impl Config {
    pub fn load() -> Result<Self, Box<dyn std::error::Error>> {
        let config = config::Config::builder()
            .add_source(config::File::with_name("config/default").required(false))
            .add_source(config::Environment::with_prefix("NECRO"))
            .build()?;

        Ok(config.try_deserialize()?)
    }

    pub fn default_config() -> Self {
        Self {
            mqtt: MqttConfig {
                broker_host: "localhost".to_string(),
                broker_port: 1883,
                client_id: "necro-scada-middleware".to_string(),
                topics: TopicsConfig {
                    setpoint: "necro-grid/moses/setpoint".to_string(),
                    sensors: "necro-grid/sensors".to_string(),
                },
            },
            modbus: ModbusConfig {
                host: "127.0.0.1".to_string(),
                port: 502,
            },
            plc: PlcConfig {
                registers: RegisterConfig {
                    ai_target_current: 100,
                    actual_current: 102,
                    battery_temp: 104,
                },
            },
        }
    }
}