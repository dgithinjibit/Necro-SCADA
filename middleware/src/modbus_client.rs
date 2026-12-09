use tokio_modbus::prelude::*;
use std::net::SocketAddr;
use tracing::{info, error};

use crate::config::Config;
use crate::error::Result;

pub struct ModbusBridge {
    client: tcp::AsyncContext,
    config: Config,
}

impl ModbusBridge {
    pub async fn new(config: Config) -> Result<Self> {
        let socket_addr = SocketAddr::from((
            config.modbus.host.parse::<std::net::IpAddr>()?,
            config.modbus.port,
        ));

        let client = tcp::connect(socket_addr, None).await?;
        
        info!("Connected to Modbus TCP at {}:{}", 
            config.modbus.host, config.modbus.port);

        Ok(Self { client, config })
    }

    pub async fn read_battery_temp(&mut self) -> Result<i16> {
        let register = self.config.plc.registers.battery_temp;
        let data = self.client.read_holding_registers(register, 1).await?;
        
        Ok(data[0] as i16)
    }

    pub async fn read_actual_current(&mut self) -> Result<i16> {
        let register = self.config.plc.registers.actual_current;
        let data = self.client.read_holding_registers(register, 1).await?;
        
        Ok(data[0] as i16)
    }

    pub async fn write_ai_target_current(&mut self, target: i16) -> Result<()> {
        let register = self.config.plc.registers.ai_target_current;
        self.client.write_single_register(register, target as u16).await?;
        
        info!("Wrote AI target current: {} ({}A)", target, target as f32 / 10.0);
        
        Ok(())
    }
}